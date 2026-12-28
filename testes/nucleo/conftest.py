from __future__ import annotations

import asyncio
import copy

import pytest

from cerebro.app import Cerebro
from cerebro.config import PADRAO
from falsos_nucleo import Card, Registro


@pytest.fixture
def registro():
    return Registro()


@pytest.fixture
async def montar(tmp_path, monkeypatch):
    """montar(modelo, ferramentas, modo="senha") -> (cerebro, card)"""
    monkeypatch.setattr("cerebro.app.PAUSA_ANTES_DE_AVISAR", 0)
    abertos = []

    async def criar(falso, ferramentas=(), modo: str = "senha", voz=None, **mudancas):
        config = copy.deepcopy(PADRAO)
        config["voz"]["ativa"] = False
        for secao, valores in mudancas.items():
            config[secao] |= valores
        c = Cerebro(config, pasta_socket=tmp_path / "s", pasta_estado=tmp_path / "e", modelo=falso,
                    ferramentas=list(ferramentas), voz=voz, modo_root=lambda: modo)
        await c.iniciar()
        card = Card(*await asyncio.open_unix_connection(c.servidor.caminho))
        abertos.append((c, card))
        await card.tipo("ola")
        return c, card

    yield criar
    for c, card in abertos:
        await card.fechar()
        await c.encerrar()
