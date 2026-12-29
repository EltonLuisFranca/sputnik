from __future__ import annotations

import pytest

from cerebro.nucleo.agente import _PROMETEU, _sensatas
from cerebro.nucleo.filtro import Chamada


@pytest.mark.parametrize("texto, promete", [
    ("O serviço falhou. Vou olhar os registros do sistema para ver o que aconteceu.", True),
    ("Vou tentar de outro jeito", True), ("Procurando o código dos olhos", True),
    ("Vou ver nos registros. Achei: a pasta do projeto não existe mais.", False),
    ("Falta a pasta do projeto. Quer que eu crie?", False)])
def test_prometer_nao_e_responder(texto, promete):
    assert bool(_PROMETEU.search(texto)) is promete


def test_passos_adiantados_num_site():
    def nav(acao, **a):
        return Chamada("navegar", {"acao": acao, **a})
    abrir, buscar, ler = nav("abrir", endereco="x"), nav("escrever", texto="y"), nav("ler")
    assert _sensatas([abrir, buscar, ler, abrir, ler]) == [abrir, buscar, ler]
    assert _sensatas([abrir, nav("clicar", numero=3), ler]) == [abrir]
    assert _sensatas([nav("clicar", numero=3)]) == [nav("clicar", numero=3)]
