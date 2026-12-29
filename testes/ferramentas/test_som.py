from cerebro.ferramentas.som import Aparelho, achar

LISTA = [Aparelho("a", "Marca Alfa SC3", True), Aparelho("b", "Placa HDMI/DP (HDMI)", False),
         Aparelho("c", "HyperZ Nuvem", False)]


def test_acha_o_aparelho():
    assert achar("para o monitor", LISTA, {}).id == "b"
    assert achar("fone", LISTA, {"fone": "HyperZ"}).id == "c"
    assert achar("rai perz", LISTA, {}).id == "c" and achar("hiperz", LISTA, {}).id == "c"
    assert achar("som", LISTA, {}) is None and achar("banana", LISTA, {}) is None
