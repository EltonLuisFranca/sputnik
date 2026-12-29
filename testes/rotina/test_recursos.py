import asyncio
from datetime import date

import pytest

from cerebro.contratos import ErroDeFerramenta
from cerebro.ditado import Ditado, pontuar, quer_ditar
from cerebro.ferramentas.copiados import Copiados, parece_segredo
from cerebro.precos import Precos, numero, preco_da_pagina
from cerebro.rotina import Rotina, avaliar, somar_previsao
from cerebro.voz.texto_ouvido import tirar_nome


@pytest.mark.parametrize("frase, sim", [
    ("Ó, agora você vai escrever o que eu for falando", True), ("Modo ditado", True), ("Escreve tudo que eu falar", True),
    ("Escreve uma mensagem para a Ana", False), ("O que você falou?", False), ("Anota aí: comprar pão", False),
    ("Anota que a Ana fala inglês", False), ("Escreve pra Ana o que eu falei ontem", False)])
def test_pedido_de_ditado(frase, sim):
    assert quer_ditar(frase) is sim


def test_pontuacao_falada():
    assert pontuar("Oi, vírgula, tudo bem ponto de interrogação") == "Oi, tudo bem?"
    assert pontuar("Fim. Nova linha. Começo") == "Fim\nComeço"


def test_ditado_escreve_e_para(monkeypatch):
    escrito = []

    async def colar(t):
        escrito.append(t)

    async def nada(*_):
        return None
    monkeypatch.setattr("cerebro.ditado.teclado.colar", colar)
    monkeypatch.setattr("cerebro.ditado.teclado.desfazer", nada)

    async def roda():
        d = Ditado()
        assert await d.frase("Bom dia a todos.")
        assert await d.frase("Vou parar de fumar amanhã.")
        assert await d.frase("Apaga isso.")
        assert not await d.frase("Até logo. Para de escrever.")
    asyncio.run(roda())
    assert escrito == ["Bom dia a todos.", " Vou parar de fumar amanhã.", " Até logo."]


@pytest.mark.parametrize("t, sim", [
    ("Xk9#mPq2vL", True), ("4111 1111 1111 1111", True), ("ghp_abcdefgh1234567890", True),
    ("https://loja.com/p/ABC123?x=1", False), ("reunião às 15h na sala 2", False), ("relatorio_Final2.pdf", False)])
def test_segredo_nao_entra(t, sim):
    assert parece_segredo(t) is sim


def test_procura_o_link_copiado():
    c = Copiados()
    c.guardar("https://exemplo.com/receita-de-bolo")
    c.guardar("lista de compras")
    assert c.procurar("aquele link que copiei hoje cedo")[0].texto.startswith("https://")
    assert c.procurar("")[0].texto == "lista de compras"
    assert c.procurar("bolo")[0].texto.endswith("bolo")
    assert not c.procurar("passagem")


def test_nome_depois_da_saudacao():
    assert tirar_nome("Bom dia, Sputnik.", ("sputnik",), True) == "Bom dia"


@pytest.mark.parametrize("t, v", [("1.234,56", 1234.56), ("1234.56", 1234.56), ("1.299", 1299), (89, 89), ("grátis", None)])
def test_numero(t, v):
    assert numero(t) == v


PAGINA = """<script type="application/ld+json">{"@graph":[{"@type":"Product","name":"Fone X",
"offers":{"@type":"Offer","price":"%s","priceCurrency":"BRL"}}]}</script>"""


def test_preco_da_pagina():
    assert preco_da_pagina(PAGINA % "199.90") == ("Fone X", 199.90)
    assert preco_da_pagina('<meta property="product:price:amount" content="50,00">')[1] == 50
    assert preco_da_pagina("<p>R$ 10,00</p>") is None


def test_vigia_avisa_so_quando_baixa(tmp_path):
    preco, avisos = [100.0], []

    async def consultar(url):
        return "Fone X", preco[0]

    async def buscar(_):
        return ["https://loja.com/a"]

    async def roda():
        p = Precos(tmp_path / "p.json", avisar=avisos.append, buscar=buscar, copiado=lambda: None, consultar=consultar)
        p._itens = [{"nome": "Fone X", "pedido": "fone", "links": ["https://loja.com/a"], "melhor": "", "preco": 100.0,
                     "menor": 100.0, "avisado": 100.0, "visto": 0, "alvo": 80}]
        item = p._itens[0]
        preco[0] = 99
        assert await p._conferir(item) is None
        preco[0] = 90
        assert "R$ 90,00" in await p._conferir(item)
        assert await p._conferir(item) is None          # não repete
        assert len(p.novidades()) == 1 and not p.novidades()
    asyncio.run(roda())


HOJE = date(2026, 1, 10)


def test_conta_da_compra():
    previsao = {"accounts": [{"id": 1, "days": [{"date": "2026-01-20", "free_balance": "200"},
                                                {"date": "2026-02-05", "free_balance": "1500"}]}]}
    serie = somar_previsao({1: 1000.0, 2: 100.0}, previsao, HOJE)
    assert [s for _, s in serie] == [1100, 300, 1600]
    assert avaliar(250, 1, serie)[0].startswith("Pode:")
    assert avaliar(500, 1, serie)[0].startswith("Melhor não") and "20/01" in avaliar(500, 1, serie)[0]
    assert avaliar(5000, 1, serie)[0].startswith("Não dá")
    assert avaliar(500, 5, serie)[0].startswith("Pode:")


def test_bom_dia_segue_mesmo_sem_financas_no_ar():
    async def ler(*_):
        raise ErroDeFerramenta("fora do ar")
    r = Rotina({"financas": {"servidor": "x", "previsao": "p", "tarefas": "t"}}, ler, lambda: ["Fone baixou."])
    texto = asyncio.run(r.bom_dia({}, None)).texto
    assert "Contas: não consegui ver agora" in texto and "Fone baixou." in texto


def test_a_receber_separa_clientes_de_lancamentos():
    async def ler(servidor, acao, argumentos):
        return {"p": {"projects": [{"name": "Loja Azul", "stats": {"to_receive_amount": "2500.00", "to_receive_jobs": 3}},
                                   {"name": "Parado", "stats": {"to_receive_amount": "0.00", "to_receive_jobs": 0}}]},
                "r": {"transactions": [{"description": "Loja Azul adiantado", "amount": "900.00", "date": "2026-12-20",
                                        "overdue": {"days_late": 9}}]}}[acao]
    r = Rotina({"financas": {"servidor": "s", "projetos": "p", "receber": "r"}}, ler)
    assert "a_receber" in {f.nome for f in r.ferramentas()}
    assert "900" not in asyncio.run(r.a_receber({}, None)).texto       # as duas juntas viravam uma soma errada
    dito = asyncio.run(r.a_receber({"previstas": True}, None)).texto
    assert "Loja Azul R$ 2.500,00, de 3 trabalhos" in dito and "Total: R$ 2.500,00" in dito and "Parado" not in dito
    assert "R$ 900,00 em 20/12 (atrasado)" in dito and "nunca some" in dito
