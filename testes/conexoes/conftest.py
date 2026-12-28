import sys
from pathlib import Path

import pytest

from cerebro.contratos import Contexto, PedidoConfirmacao

AQUI = Path(__file__).parent


def _programa(pasta: Path, nome: str, script: str) -> None:
    pasta.mkdir(exist_ok=True)
    (pasta / nome).write_text(f'#!/bin/sh\nexec "{sys.executable}" "{AQUI / script}" "$@"\n')
    (pasta / nome).chmod(0o755)


@pytest.fixture(autouse=True)
def isolado(tmp_path, monkeypatch):
    """Nenhum teste toca no cofre, na configuração nem no Claude de verdade."""
    programas = tmp_path / "programas"
    _programa(programas, "claude", "claude_falso.py")
    _programa(programas, "secret-tool", "cofre_falso.py")
    monkeypatch.setenv("PATH", f"{programas}:/usr/bin:/bin")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "estado"))
    monkeypatch.setenv("FALSO_REGISTRO", str(tmp_path / "registro.jsonl"))
    monkeypatch.setenv("FALSO_COFRE", str(tmp_path / "cofre"))


class ContextoFalso(Contexto):
    def __init__(self, resposta: bool = True) -> None:
        self.pedidos: list[PedidoConfirmacao] = []
        self.passos: list[str] = []
        self.resposta = resposta

        async def confirmar(pedido):
            self.pedidos.append(pedido)
            return self.resposta

        super().__init__(
            externo=False, confirmar=confirmar, informar=lambda passo, _: self.passos.append(passo)
        )


@pytest.fixture
def novo_ctx():
    return ContextoFalso


@pytest.fixture
def ctx():
    return ContextoFalso()
