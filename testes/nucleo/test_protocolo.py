from __future__ import annotations

import asyncio
import json
import stat

import pytest

from cerebro.contratos import Risco
from cerebro.nucleo.servidor import JaRodando, SeparadorDeLinhas, Servidor

from falsos_nucleo import Card, ModeloFalso, Registro, chamar, dizer


def test_linhas_cortadas_ao_meio_e_grandes_demais():
    s = SeparadorDeLinhas(maximo=20)
    assert s.alimentar(b'{"t":"fal') == []
    assert s.alimentar(b'ar"}\n\n{"t"') == [b'{"t":"falar"}']
    assert s.alimentar(b':"x"}\n') == [b'{"t":"x"}']
    assert s.alimentar(b"x" * 50) == []
    assert s.alimentar(b"y" * 50 + b"\nok\n") == [b"ok"]


async def test_pasta_so_do_dono_e_uma_instancia(tmp_path):
    a = Servidor(tmp_path / "s", lambda m, c: None)
    await a.iniciar()
    assert stat.S_IMODE((tmp_path / "s").stat().st_mode) == 0o700
    with pytest.raises(JaRodando):
        await Servidor(tmp_path / "s", lambda m, c: None).iniciar()
    await a.encerrar()
    a.caminho.touch()       # sobra de um processo que morreu
    b = Servidor(tmp_path / "s", lambda m, c: None)
    await b.iniciar()
    await b.encerrar()


async def test_mensagem_ruim_nao_derruba(montar):
    c, card = await montar(ModeloFalso([dizer("Oi.")]))
    for lixo in (b"isto nao e json\n", b"[1,2]\n", b'{"t":7}\n', b'{"t":"inventada"}\n', b"\xff\xfe\n",
                 b"[" * 100_000 + b"\n", b'{"t":"resposta"}\n', b'{"t":"cancelar"}\n', b'{"t":"pedido","texto":5}\n'):
        card.escritor.write(lixo)
    card.escritor.write(b'{"t":"pedido",')
    await card.escritor.drain()
    await asyncio.sleep(0.05)
    card.escritor.write(b'"texto":"ol\xc3\xa1"}\n')
    await card.tipo("texto_fim")
    assert card.texto().strip() == "Oi."


async def test_onda_descartavel_e_o_resto_nunca(tmp_path):
    s = Servidor(tmp_path / "s", lambda m, c: None)
    await s.iniciar()
    leitor, escritor = await asyncio.open_unix_connection(s.caminho, limit=2**20)
    await asyncio.sleep(0.05)
    for i in range(3000):       # o card não lê nada enquanto isso
        s.transmitir({"t": "onda", "b": [0.5] * 24, "voz": True, "i": i})
        if i % 3 == 0:
            s.transmitir({"t": "texto", "id": "r", "acrescenta": "x" * 300, "i": i})
        if i % 100 == 0:
            await asyncio.sleep(0)
    s.transmitir({"t": "fim"})
    recebidas = []
    async with asyncio.timeout(5):
        async for linha in leitor:
            recebidas.append(json.loads(linha))
            if len([m for m in recebidas if m["t"] != "onda"]) == 1001 and recebidas[-1]["t"] == "onda":
                break
    textos = [m["i"] for m in recebidas if m["t"] == "texto"]
    ondas = [m["i"] for m in recebidas if m["t"] == "onda"]
    assert textos == list(range(0, 3000, 3))
    assert len(ondas) < 300 and ondas[-1] == 2999      # a última sempre chega
    escritor.close()
    await s.encerrar()


async def test_cliente_que_nunca_le_e_desligado(tmp_path, monkeypatch):
    monkeypatch.setattr("cerebro.nucleo.servidor.PENDENTE_MAXIMO", 100_000)
    s = Servidor(tmp_path / "s", lambda m, c: None)
    await s.iniciar()
    _, escritor = await asyncio.open_unix_connection(s.caminho)
    await asyncio.sleep(0.05)
    for _ in range(100):
        s.transmitir({"t": "texto", "acrescenta": "x" * 10_000})
    await asyncio.sleep(0.05)
    assert s.clientes == 0
    escritor.close()
    await s.encerrar()


async def test_sincronizar_depois_de_reconectar(montar):
    r = Registro()
    c, card = await montar(ModeloFalso([dizer("Primeira."), chamar("gravar")]), [r.fazer("gravar", Risco.MUDA)])
    card.mandar(t="pedido", texto="um")
    await card.tipo("texto_fim")
    card.mandar(t="pedido", texto="dois")
    pedida = await card.tipo("confirmar")
    await card.fechar()

    novo = Card(*await asyncio.open_unix_connection(c.servidor.caminho))
    novo.mandar(t="sincronizar")
    await novo.tipo("estado")
    tipos = [m["t"] for m in novo.recebidas]
    assert tipos[:2] == ["ola", "ola"] and tipos[-1] == "estado"
    # O card mostra o pedido em andamento, e não a resposta do anterior embaixo dele.
    assert (await novo.tipo("pedido"))["texto"] == "dois" and novo.texto() == ""
    assert await novo.tipo("confirmar") == pedida
    assert novo.recebidas[-1]["estado"] == "confirmar"
    novo.mandar(t="resposta", id=pedida["id"], ok=True)
    await novo.tipo("confirmar_fim", motivo="confirmada")
    await novo.fechar()


async def test_confirmacao_chega_antes_do_estado(montar, registro):
    c, card = await montar(ModeloFalso([chamar("gravar")]), [registro.fazer("gravar", Risco.MUDA)])
    card.mandar(t="pedido", texto="grava")
    await card.tipo("estado", estado="confirmar")
    tipos = [(m["t"], m.get("estado")) for m in card.recebidas]
    assert tipos.index(("confirmar", None)) < tipos.index(("estado", "confirmar"))
