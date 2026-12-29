from __future__ import annotations

import pytest

from cerebro.contratos import ErroDeFerramenta
from cerebro.ferramentas import janelas
from cerebro.tela_cheia import TelaCheia, entender

TELAS = [janelas.Tela(n, d, False, n == "DP-1") for n, d in (("DP-1", "LG Ultra"), ("DP-2", "Dell"), ("DP-3", "AOC"))]


@pytest.mark.parametrize("frase, ligada, certo", [
    ("Usar o modo fullscreen.", False, ("abrir", "")),
    ("Sputnik, abre o modo full screen", False, ("abrir", "")),
    ("Entra no modo tela cheia, por favor", False, ("abrir", "")),
    ("usar modo tela cheia na tela da sala", False, ("abrir", "tela da sala")),
    ("entra em tela cheia", False, ("abrir", "")),
    ("sai do modo fullscreen", True, ("fechar", "")),
    ("Fecha a tela cheia.", True, ("fechar", "")),
    ("vai para a outra tela", True, ("mover", "outra tela")),
    ("sai da tela cheia", False, None),                 # fechado: a frase é sobre outro programa
    ("vai para a outra tela", False, None),
    ("coloca em tela cheia", False, None),
    ("coloca o vídeo em tela cheia", False, None),
    ("abre o YouTube em tela cheia", False, None),
    ("como eu uso o modo fullscreen no jogo", False, None),
])
def test_entende_so_o_que_e_com_ele(frase, ligada, certo):
    assert entender(frase, ligada) == certo


async def test_abre_na_tela_padrao_muda_e_fecha(monkeypatch):
    async def telas():
        return TELAS
    monkeypatch.setattr(janelas, "telas", telas)
    ditas: list = []
    t = TelaCheia({"tela": "DP-3"}, {"sala": "DP-2"}, ditas.append)
    await t.fazer("abrir")
    await t.fazer("mover", "outra tela")
    await t.fazer("mover", "sala")
    await t.fazer("fechar")
    assert [(m["ligado"], m["tela"]) for m in ditas] == [(True, "DP-3"), (True, "DP-1"), (True, "DP-2"), (False, "DP-2")]


async def test_nao_abre_sem_memoria_de_video():
    t = TelaCheia({}, {}, lambda m: None, lambda: True)
    with pytest.raises(ErroDeFerramenta, match="memória"):
        await t.fazer("abrir")
    assert not t.ligada


async def test_modo_debug_liga_e_desliga():
    ditas: list = []
    t = TelaCheia({"debug": True}, {}, ditas.append)
    assert t.mensagem()["debug"] and entender("tira o modo debug", False) is None
    await t.fazer("abrir")
    await t.fazer(*entender("Tira o modo debug.", True))
    await t.fazer(*entender("liga o debug", True))
    assert [m["debug"] for m in ditas] == [True, False, True] and t.ligada
