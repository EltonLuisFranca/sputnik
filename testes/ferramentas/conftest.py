"""Pasta pessoal falsa e programas de mentira: nenhum teste toca na sessão de verdade."""

import os
import stat
from dataclasses import dataclass, field

import pytest

from cerebro.contratos import Contexto
from cerebro.ferramentas import criar_ferramentas


@dataclass
class Bancada:
    casa: object
    resposta: bool = True
    pedidos: list = field(default_factory=list)

    def ctx(self, externo=False, urls=()):
        async def confirmar(pedido):
            self.pedidos.append(pedido)
            return self.resposta
        return Contexto(externo, confirmar, lambda passo, progresso: None, frozenset(urls))

    def ferramenta(self, nome, **config):
        return next(f for f in criar_ferramentas(config) if f.nome == nome)

    async def usar(self, nome, args, ctx=None, **config):
        return await self.ferramenta(nome, **config).executar(args, ctx or self.ctx())


@pytest.fixture
def bancada(tmp_path, monkeypatch):
    casa = tmp_path / "casa"
    casa.mkdir()
    for nome in list(os.environ):
        if nome.startswith("XDG_") and nome != "XDG_RUNTIME_DIR":
            monkeypatch.delenv(nome)
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.setenv("XDG_DATA_DIRS", str(tmp_path / "dados"))
    return Bancada(casa)


@pytest.fixture
def falsos(tmp_path, monkeypatch):
    """Cria programas de mentira que registram como foram chamados."""
    pasta = tmp_path / "bin"
    pasta.mkdir()
    registro = tmp_path / "chamadas"
    registro.touch()
    monkeypatch.setenv("PATH", f"{pasta}:{os.environ['PATH']}")

    class Falsos:
        def criar(self, nome, corpo=""):
            arquivo = pasta / nome
            arquivo.write_text(f'#!/bin/sh\nprintf "%s\\n" "{nome} $*" >> "{registro}"\n{corpo}\n')
            arquivo.chmod(arquivo.stat().st_mode | stat.S_IXUSR)

        @property
        def chamadas(self):
            return registro.read_text().splitlines()

    return Falsos()
