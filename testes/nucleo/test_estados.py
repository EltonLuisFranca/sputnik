import pytest

from cerebro.nucleo.estados import PRIORIDADE, Estados


def test_prioridade_do_documento():
    vistos = []
    e = Estados(vistos.append)
    for estado in reversed(PRIORIDADE):
        e.mudar(**{estado: True})
        assert e.atual == estado
    for estado, proximo in zip(PRIORIDADE, [*PRIORIDADE[1:], "repouso"]):
        e.mudar(**{estado: False})
        assert e.atual == proximo


def test_so_avisa_quando_muda():
    vistos = []
    e = Estados(vistos.append)
    e.mudar(ouvindo=True)
    e.mudar(pensando=True)      # escondido por "ouvindo"
    e.mudar(ouvindo=True)
    assert [m["estado"] for m in vistos] == ["ouvindo"]
    e.mudar(mudo=True)
    assert vistos[-1]["mudo"] is True and vistos[-1]["estado"] == "ouvindo"


def test_estado_inventado():
    with pytest.raises(ValueError):
        Estados(lambda m: None).mudar(voando=True)
