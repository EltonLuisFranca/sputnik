"""Transforma o som do microfone nas 24 faixas que o card desenha (docs/04)."""

from __future__ import annotations

import numpy as np

from .ajustes import BLOCO, TAXA

FAIXAS = 24
_JANELA = 1024
_PASSO_MS = 1000 * BLOCO / TAXA
_SOBE = 1 - np.exp(-_PASSO_MS / 30)
_DESCE = 1 - np.exp(-_PASSO_MS / 180)
_FOLGA_DB = 4.0        # o ruído oscila em torno da média: abaixo disto é zero
_ALCANCE_MIN_DB = 25.0


class Onda:
    def __init__(self) -> None:
        self._hann = np.hanning(_JANELA).astype(np.float32)
        self._ultimos = np.zeros(_JANELA, np.float32)
        bordas = np.geomspace(80, 6000, FAIXAS + 1) * _JANELA / TAXA
        # Nos graves uma faixa é mais estreita que um ponto da FFT: garante pelo menos um.
        self._inicio = np.floor(bordas[:-1]).astype(int)
        self._fim = np.maximum(np.ceil(bordas[1:]).astype(int), self._inicio + 1)
        self._piso = np.full(FAIXAS, -60.0)
        self._quietos = 0
        self._teto = -20.0
        self._valores = np.zeros(FAIXAS)

    def quadro(self, bloco: np.ndarray, voz: bool) -> list[float]:
        """Chame a cada bloco, com ou sem voz: é no silêncio que se aprende o piso de ruído."""
        self._ultimos = np.concatenate([self._ultimos[BLOCO:], bloco])
        potencia = np.abs(np.fft.rfft(self._ultimos * self._hann)) ** 2 / _JANELA
        acumulada = np.concatenate([[0.0], np.cumsum(potencia)])
        media = (acumulada[self._fim] - acumulada[self._inicio]) / (self._fim - self._inicio)
        db = 10 * np.log10(np.maximum(media, 1e-10))
        if not voz:
            self._quietos += 1
            self._piso += (db - self._piso) * max(0.03, 1 / self._quietos)
        else:
            pico = float(db.max())
            self._teto += (pico - self._teto) * (0.3 if pico > self._teto else 0.01)
        piso = self._piso + _FOLGA_DB
        alvo = np.clip((db - piso) / np.maximum(self._teto - piso, _ALCANCE_MIN_DB), 0, 1)
        if not voz:
            alvo = np.zeros(FAIXAS)
        self._valores += (alvo - self._valores) * np.where(alvo > self._valores, _SOBE, _DESCE)
        return [round(float(v), 3) for v in self._valores]
