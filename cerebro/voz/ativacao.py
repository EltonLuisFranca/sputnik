"""Palavra de ativação. O modelo é trocado só pela configuração (`modelo_ativacao`)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from livekit.wakeword import WakeWordModel

from .detector import opcoes_leves


class Ativador:
    def __init__(self, caminho: Path | str) -> None:
        self._modelo = WakeWordModel([caminho], sess_options=opcoes_leves())

    def nota(self, bloco: np.ndarray) -> float:
        """De 0 a 1. O modelo avança a cada 80 ms: entre um passo e outro, devolve 0."""
        return max(self._modelo.predict(bloco).values())

    def zerar(self) -> None:
        self._modelo.reset()
