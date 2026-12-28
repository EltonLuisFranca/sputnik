"""Voz: escuta, onda, ativação, transcrição e fala. O núcleo só usa `criar_voz`."""

from __future__ import annotations

from typing import Any

from cerebro.contratos import Voz


def criar_voz(config: dict[str, Any]) -> Voz:
    from .ajustes import Ajustes
    from .motor import VozLocal

    # Aceita a seção [voz] ou a configuração inteira.
    secao = config.get("voz")
    if not isinstance(secao, dict):
        secao = {k: v for k, v in config.items() if not isinstance(v, dict)}
    return VozLocal(Ajustes.de(secao))
