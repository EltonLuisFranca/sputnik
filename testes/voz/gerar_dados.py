"""Refaz os áudios de teste com o Piper. Só voz sintética, nunca a de uma pessoa.

    python testes/voz/gerar_dados.py
"""

import wave
from pathlib import Path

import numpy as np

from cerebro.voz.ajustes import Ajustes
from cerebro.voz.fala import VozPiper

# "Hei Djárvis" é a grafia que faz a voz brasileira dizer "hey jarvis".
FRASES = {
    "ativacao": "Hei Djárvis!",
    "emendada": "Hei Djárvis, abre o navegador e aumenta o volume.",
    "pergunta": "Que horas são agora?",
    "sem_chamar": "Abre o Spotify e toca uma música.",
}


def para_16k(audio: np.ndarray, taxa: int) -> np.ndarray:
    n = np.arange(-32, 33)
    filtro = np.sinc(n * 16000 / taxa) * np.hamming(65)
    suave = np.convolve(audio.astype(np.float64), filtro / filtro.sum(), "same")
    onde = np.arange(int(len(suave) * 16000 / taxa)) * taxa / 16000
    return (np.interp(onde, np.arange(len(suave)), suave) * 0.4).astype("<i2")


if __name__ == "__main__":
    pasta = Path(__file__).parent / "dados"
    pasta.mkdir(exist_ok=True)
    voz = VozPiper(Ajustes().modelo("pt_BR-faber-medium", ".onnx"))
    for nome, frase in FRASES.items():
        audio = para_16k(np.concatenate(list(voz.sintetizar(frase))), voz.taxa)
        with wave.open(str(pasta / f"{nome}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(audio.tobytes())
