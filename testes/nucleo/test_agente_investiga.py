from __future__ import annotations

import pytest

from cerebro.nucleo.agente import _PROMETEU


@pytest.mark.parametrize("texto, promete", [
    ("O serviço falhou. Vou olhar os registros do sistema para ver o que aconteceu.", True),
    ("Vou tentar de outro jeito", True), ("Procurando o código dos olhos", True),
    ("Vou ver nos registros. Achei: a pasta do projeto não existe mais.", False),
    ("Falta a pasta do projeto. Quer que eu crie?", False)])
def test_prometer_nao_e_responder(texto, promete):
    assert bool(_PROMETEU.search(texto)) is promete
