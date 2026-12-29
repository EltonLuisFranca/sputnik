import asyncio
import json
import logging
import time

import pytest
from servidor_falso import TOKEN, Falso

from cerebro.conexoes import cofre, criar_conexoes
from cerebro.contratos import ErroDeFerramenta, Risco


@pytest.fixture(params=["nova", "antiga"])
def falso(request, tmp_path):
    (tmp_path / "cofre").mkdir()
    (tmp_path / "cofre" / "loja").write_text(TOKEN)
    f = Falso(request.param)
    yield f
    f.fechar()


@pytest.fixture
async def loja(falso):
    """(buscar, usar), já com a lista de ações carregada."""
    c = criar_conexoes({"claude": {"ativo": False}, "mcp": {"loja": {"url": falso.url, "limite_s": 2}}})
    await c.iniciar()
    await asyncio.gather(*c._abrindo)
    yield c.ferramentas()
    await c.encerrar()


async def usar(loja, ctx, acao, **argumentos):
    return await loja[1].executar({"acao": acao, "argumentos": argumentos}, ctx)


async def test_busca_devolve_poucas_com_esquema(loja, ctx):
    r = await loja[0].executar({"o_que": "listar produtos"}, ctx)
    assert r.ok and r.externo
    assert r.texto.startswith("loja_list-products [só consulta]")
    assert "Use `loja_list-products` antes de vender." in r.texto and "bla bla" not in r.texto
    r = await loja[0].executar({"o_que": "criar pedido"}, ctx)
    assert "obrigatório customer_id: inteiro (Código do cliente)" in r.texto
    assert "um de novo, pago" in r.texto
    assert len(r.texto) < 3000
    r = await loja[0].executar({"o_que": "zebra"}, ctx)
    assert not r.ok and "products" in r.texto


async def test_riscos(loja):
    def risco(acao):
        return loja[1].risco({"acao": acao, "argumentos": {}})

    assert risco("loja_list-products") is Risco.LEITURA
    assert risco("loja_create-order") is Risco.MUDA
    assert risco("loja_sync") is Risco.MUDA
    assert risco("loja_delete-order") is Risco.SEMPRE
    assert risco("loja_reset-stock") is Risco.SEMPRE
    assert risco("nao_existe") is Risco.MUDA


async def test_chamada_e_descricao(loja, falso, ctx):
    args = {"servidor": "loja", "acao": "loja_create_order",
            "argumentos": {"customer_id": 7, "region": "são paulo"}}
    resumo, detalhe = loja[1].descrever(args)
    assert "loja_create-order" in detalhe and '"region": "são paulo"' in detalhe
    r = await loja[1].executar(args, ctx)
    assert r.ok and r.externo and r.texto == '{"ok":true}'
    metodo, corpo, cabecalhos = falso.pedidos[-1]
    assert metodo == "tools/call" and corpo["params"]["name"] == "loja_create-order"
    assert corpo["params"]["arguments"] == args["argumentos"]
    if falso.geracao == "nova":
        assert cabecalhos["Mcp-Name"] == "loja_create-order"
        assert cabecalhos["Mcp-Param-Region"].startswith("=?base64?")


@pytest.mark.parametrize("argumentos,trecho", [
    ({}, "falta 'customer_id'"),
    ({"customer_id": "7"}, "'customer_id' deve ser inteiro"),
    ({"customer_id": 7, "status": "x"}, "um destes: novo, pago"),
    ({"customer_id": 7, "cliente": 1}, "'cliente' não existe"),
    ({"customer_id": 7, "day": "amanhã"}, "AAAA-MM-DD"),
    ("nada", "objeto JSON"),
])
async def test_argumento_errado_nao_sai_daqui(loja, falso, ctx, argumentos, trecho):
    antes = len(falso.pedidos)
    args = {"acao": "loja_create-order", "argumentos": argumentos}
    with pytest.raises(ErroDeFerramenta, match=trecho):
        loja[1].descrever(args)
    with pytest.raises(ErroDeFerramenta, match=trecho):
        await loja[1].executar(args, ctx)
    assert len(falso.pedidos) == antes


async def test_modelo_pequeno_erra_a_forma(loja, falso, ctx):
    await loja[1].executar({"acao": "create-order", "customer_id": 1}, ctx)
    assert falso.pedidos[-1][1]["params"]["arguments"] == {"customer_id": 1}
    with pytest.raises(ErroDeFerramenta, match="Parecidas: loja_create-order"):
        await usar(loja, ctx, "criar pedido")


async def test_nao_repete_o_que_muda(loja, falso, ctx):
    falso.defeito = lambda corpo: corpo["method"] == "tools/call"
    falso.pedidos.clear()
    with pytest.raises(ErroDeFerramenta, match="Não sei se foi executado"):
        await usar(loja, ctx, "loja_create-order", customer_id=1)
    assert falso.metodos() == ["tools/call"]
    falso.pedidos.clear()
    with pytest.raises(ErroDeFerramenta):
        await usar(loja, ctx, "loja_list-products")
    assert falso.metodos() == ["tools/call"] * 2


async def test_demora_e_limite(loja, falso, ctx):
    falso.atraso = 3
    inicio = time.monotonic()
    with pytest.raises(ErroDeFerramenta, match="Não sei se foi executado"):
        await usar(loja, ctx, "loja_sync")
    assert time.monotonic() - inicio < 2.8


async def test_sessao_expirada_reabre(loja, falso, ctx):
    falso.sessao = "s2"
    respostas = await asyncio.gather(*(usar(loja, ctx, "loja_create-order", customer_id=i) for i in range(3)))
    assert all(r.ok for r in respostas)
    if falso.geracao == "antiga":
        assert falso.pedidos[-1][2]["Mcp-Session-Id"] == "s2"


async def test_eventos_corte_e_erros(loja, falso, ctx):
    falso.sse = True
    falso.resultado = {"content": [{"type": "text", "text": "á" * 20_000}]}
    r = await usar(loja, ctx, "loja_list-products")
    assert r.ok and len(r.texto) < 5200 and "resposta cortada" in r.texto
    falso.resultado = {"content": [{"type": "text", "text": "sem estoque"}], "isError": True}
    r = await usar(loja, ctx, "loja_sync")
    assert not r.ok and r.externo and r.texto == "sem estoque"
    falso.resultado = {"error": "campo inválido"}
    r = await usar(loja, ctx, "loja_sync")
    assert not r.ok and r.externo and "campo inválido" in r.texto
    falso.resultado = {"content": [{"type": "text", "text": "x" * (5 * 1024 * 1024)}]}
    with pytest.raises(ErroDeFerramenta, match="grande demais"):
        await usar(loja, ctx, "loja_list-products")


async def test_fora_do_ar_nao_derruba_e_volta(falso, ctx, tmp_path):
    c = criar_conexoes({"mcp": {
        "morto": {"url": "http://127.0.0.1:1/mcp"}, "loja": {"url": falso.url}, "ruim": {"x": 1},
    }})
    await c.iniciar()
    _, claude, buscar, usar_ = c.ferramentas()
    assert buscar.parametros["properties"]["servidor"]["enum"] == ["morto", "loja"]
    with pytest.raises(ErroDeFerramenta, match="fora do ar"):
        await buscar.executar({"servidor": "morto", "o_que": "x"}, ctx)
    with pytest.raises(ErroDeFerramenta, match="Use um destes"):
        await buscar.executar({"o_que": "x"}, ctx)
    assert (await buscar.executar({"servidor": "loja", "o_que": "produtos"}, ctx)).ok
    await c.encerrar()


async def test_token_recusado_e_nao_vaza(falso, ctx, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    (tmp_path / "cofre" / "loja").write_text("chave-errada")
    c = criar_conexoes({"mcp": {"loja": {"url": falso.url}}})
    with pytest.raises(ErroDeFerramenta, match="não aceitou a chave") as erro:
        await c.ferramentas()[2].executar({"o_que": "x"}, ctx)
    await c.encerrar()
    assert "chave-errada" not in caplog.text + str(erro.value)


async def test_http_so_na_propria_maquina(ctx):
    c = criar_conexoes({"mcp": {"x": {"url": "http://exemplo.com/mcp"}}})
    with pytest.raises(ErroDeFerramenta, match="https://"):
        await c.ferramentas()[2].executar({"o_que": "x"}, ctx)


async def test_cofre(tmp_path, monkeypatch):
    assert await cofre.ler("a") == ""
    await cofre.guardar("a", "segredo123")
    assert await cofre.ler("a") == "segredo123"
    await cofre.remover("a")
    assert await cofre.ler("a") == ""

    monkeypatch.setenv("FALSO_COFRE_QUEBRADO", "1")
    await cofre.guardar("a", "segredo123")
    arquivo = tmp_path / "config/sputnik/tokens/a"
    assert arquivo.stat().st_mode & 0o777 == 0o600
    assert await cofre.ler("a") == "segredo123"
    await cofre.remover("a")
    assert not arquivo.exists()

    registro = (tmp_path / "registro.jsonl").read_text()
    assert "store" in registro and "segredo123" not in registro
    with pytest.raises(ValueError):
        await cofre.ler("../fora")


def test_esquema():
    from cerebro.conexoes.esquema import conferir, resumir

    esquema = json.loads("""{"type":"object","$defs":{"i":{"type":"object","required":["n"],
      "properties":{"n":{"type":"integer","minimum":1}}}},
      "properties":{"itens":{"type":"array","items":{"$ref":"#/$defs/i"}},
      "opc":{"anyOf":[{"type":"string"},{"type":"null"}]},"livre":{"type":"object"}}}""")
    assert conferir({"itens": [{"n": 1}, {"n": 2.0}], "opc": None, "livre": {"a": 1}}, esquema) == []
    assert conferir({"itens": [{"n": 0}]}, esquema) == ["'itens[0].n' deve ser no mínimo 1"]
    assert conferir({"itens": [{}]}, esquema) == ["falta 'itens[0].n'"]
    assert conferir({"itens": [{"n": True}]}, esquema) == ["'itens[0].n' deve ser inteiro"]
    assert conferir({"opc": 3}, esquema)
    assert conferir({"x": 1}, {}) == []
    assert "opcional itens: lista de objeto" in resumir(esquema)
