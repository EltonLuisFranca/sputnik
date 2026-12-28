"""Detector de voz (Silero VAD em ONNX) e o começo e o fim da fala."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import onnxruntime as ort

from .ajustes import TAXA, blocos


def opcoes_leves() -> ort.SessionOptions:
    """Um núcleo só e sem espera ativa: roda o tempo todo em segundo plano."""
    opcoes = ort.SessionOptions()
    opcoes.intra_op_num_threads = 1
    opcoes.inter_op_num_threads = 1
    opcoes.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return opcoes


class DetectorDeVoz:
    """Cada bloco vai precedido das 64 últimas amostras do anterior. Sem elas o modelo não dá erro:
    só responde perto de zero para sempre."""

    def __init__(self, caminho: Path | str) -> None:
        self._sessao = ort.InferenceSession(
            str(caminho), opcoes_leves(), providers=["CPUExecutionProvider"]
        )
        self._taxa = np.array(TAXA, np.int64)
        self.zerar()

    def zerar(self) -> None:
        self._estado = np.zeros((2, 1, 128), np.float32)
        self._contexto = np.zeros(64, np.float32)

    def probabilidade(self, bloco: np.ndarray) -> float:
        entrada = np.concatenate([self._contexto, bloco])[None]
        saida, self._estado = self._sessao.run(
            None, {"input": entrada, "state": self._estado, "sr": self._taxa}
        )
        self._contexto = bloco[-64:].copy()
        return float(saida[0, 0])


class Trecho:
    """Começo: acima do limiar por 2 blocos. Fim: abaixo do limiar baixo por `fim_s`."""

    def __init__(self, limiar: float, limiar_baixo: float, fim_s: float) -> None:
        self._limiar, self._limiar_baixo = limiar, limiar_baixo
        self._fim = blocos(fim_s)
        self.zerar()

    def zerar(self) -> None:
        self.ativo = False
        self.inicio = 0      # número do bloco em que a fala começou
        self.silencio = 0    # blocos desde a última voz
        self.seguidos = 0    # blocos com voz, sem silêncio no meio

    def bloco(self, numero: int, p: float) -> None:
        if p >= self._limiar:
            self.seguidos += 1
        elif p < self._limiar_baixo:
            self.seguidos = 0
        self.silencio = 0 if p >= self._limiar_baixo else self.silencio + 1
        if not self.ativo and self.seguidos >= 2:
            self.ativo, self.inicio = True, numero - 1
        elif self.ativo and self.silencio >= self._fim:
            self.ativo = False
