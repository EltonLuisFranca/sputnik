"""Ferramentas do assistente e acesso à internet.

Configuração, toda opcional: provedor, searxng_url, max_texto_pagina, max_texto_arquivo,
max_texto_comando, limite_comando_s, telas, som.
"""

from __future__ import annotations

from typing import Any

from cerebro.contratos import Ferramenta

from . import acoes, arquivos, comandos, internet, investigar, janelas, sistema, som


def criar_ferramentas(config: dict[str, Any]) -> list[Ferramenta]:
    return [f for modulo in (internet, sistema, som, arquivos, acoes, janelas, investigar, comandos) for f in modulo.criar(config)]
