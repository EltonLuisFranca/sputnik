from __future__ import annotations

import pytest

from cerebro import visao
from cerebro.contratos import Contexto, ErroDeFerramenta
from cerebro.ferramentas.janelas import Janela


async def test_olha_a_janela_em_uso_ou_a_tela(monkeypatch):
    fotos, livre = [], [2000]

    async def abertas():
        return [Janela("0xa", "editor", "nota.txt", 0), Janela("0xb", "raposa", "Loja", 1)]

    async def ler(o_que):
        return [{"address": "0xa", "stableId": "1a", "size": [1000, 800]}, {"address": "0xb", "stableId": "1b", "size": [10, 10]}]

    async def fotografar(args, largura, altura):
        fotos.append(args)
        return b"\x89PNG"

    async def olhar(imagem, pergunta):
        return "há um erro" if "que erro" in pergunta else ""
    for nome, falso in (("janelas_abertas", abertas), ("_ler", ler), ("fotografar", fotografar)):
        monkeypatch.setattr(visao, nome, falso)
    f = visao.ferramentas(olhar, {}, lambda: livre[0])[0]
    ctx = Contexto(False, None, lambda *_: None)
    r = await f.executar({"pergunta": "que erro é esse?"}, ctx)
    assert "há um erro" in r.texto and "nota.txt" in r.texto and r.externo and f.privada
    await f.executar({"pergunta": "x", "onde": "raposa"}, ctx)
    assert fotos == [["-T", "1a"], ["-T", "1b"]]
    livre[0] = 300
    with pytest.raises(ErroDeFerramenta, match="memória da placa"):
        await f.executar({"pergunta": "x"}, ctx)


@pytest.mark.parametrize("dito, tela", [("tela", True), ("a tela inteira", True), ("minha tela", True), ("monitor", True),
                                        ("", False), ("navegador", False), ("telegram", False)])
def test_tela_ou_janela(dito, tela):
    assert bool(visao._TELA.match(dito)) is tela
