import wave
from pathlib import Path

import numpy as np
import pytest

from cerebro.voz.ajustes import BLOCO, Ajustes

TAXA = 16000
DADOS = Path(__file__).parent / "dados"
_acaso = np.random.default_rng(7)

precisa_modelos = pytest.mark.skipif(
    not all(Ajustes().modelo(m, ".onnx").exists()
            for m in ("silero_vad", "hey_jarvis", "pt_BR-faber-medium")),
    reason="modelos não baixados: python -m cerebro.voz.baixar",
)


def fala(nome: str) -> np.ndarray:
    with wave.open(str(DADOS / f"{nome}.wav")) as w:
        return np.frombuffer(w.readframes(w.getnframes()), "<i2")


def silencio(s: float) -> np.ndarray:
    return np.zeros(int(s * TAXA), np.int16)


def ruido(s: float, forca: float = 60) -> np.ndarray:
    return _acaso.normal(0, forca, int(s * TAXA)).astype(np.int16)


def digitacao(s: float) -> np.ndarray:
    """Estalos curtos e fortes, sete por segundo, sobre um ruído fraco."""
    x = ruido(s, 30).astype(np.float64)
    estalo = _acaso.normal(0, 1, 400) * np.exp(-np.arange(400) / 60)
    for inicio in range(0, len(x) - 400, TAXA // 7):
        x[inicio:inicio + 400] += estalo * _acaso.uniform(3000, 9000)
    return np.clip(x, -32768, 32767).astype(np.int16)


def ventilador(s: float) -> np.ndarray:
    x = np.cumsum(_acaso.normal(0, 40, int(s * TAXA)))
    x -= np.convolve(x, np.ones(800) / 800, "same")
    return np.clip(x * 2, -32768, 32767).astype(np.int16)


def juntar(*partes: np.ndarray) -> np.ndarray:
    """Emenda os trechos com um chiado de fundo, como num microfone de verdade."""
    x = np.concatenate(partes).astype(np.int32)
    return np.clip(x + ruido(len(x) / TAXA + 0.01, 20)[: len(x)], -32768, 32767).astype(np.int16)


def em_blocos(x: np.ndarray) -> list[np.ndarray]:
    return [x[i:i + BLOCO] for i in range(0, len(x) - BLOCO + 1, BLOCO)]


class Ouvinte:
    """Guarda os avisos na ordem em que chegaram."""

    def __init__(self) -> None:
        self.avisos: list[tuple] = []

    def __getattr__(self, nome: str):
        if nome.startswith("_"):
            raise AttributeError(nome)
        return lambda *a: self.avisos.append((nome, *a))

    def nomes(self) -> list[str]:
        return [a[0] for a in self.avisos if a[0] not in ("onda", "percebeu", "ouviu")]

    def de(self, nome: str) -> list[tuple]:
        return [a[1:] for a in self.avisos if a[0] == nome]
