"""Fala do assistente: Piper frase a frase, tocado pelo `pw-play` num processo filho.

Calar é matar o processo: o que estava guardado nele some junto.
"""

from __future__ import annotations

import logging
import queue
import subprocess
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Protocol

import numpy as np

from .leitura import frases
from .processo import abrir, matar

log = logging.getLogger(__name__)


class Sintetizador(Protocol):
    taxa: int

    def sintetizar(self, frase: str) -> Iterator[np.ndarray]: ...


class Saida(Protocol):
    def escrever(self, audio: np.ndarray) -> None: ...
    def terminar(self) -> None: ...   # espera tocar tudo
    def matar(self) -> None: ...


class VozPiper:
    def __init__(self, caminho: Path, ritmo: float = 1.0) -> None:
        from piper_tts import PiperVoice, SynthesisConfig

        self._voz = PiperVoice.load(caminho)
        self._opcoes = SynthesisConfig(length_scale=self._voz.config.length_scale * ritmo)
        self.taxa = self._voz.config.sample_rate
        list(self.sintetizar("Pronto."))  # a primeira vez é mais lenta

    def sintetizar(self, frase: str) -> Iterator[np.ndarray]:
        for pedaco in self._voz.synthesize(frase, self._opcoes):
            yield _aparar(pedaco.audio_int16_array, self.taxa // 50)


def _aparar(audio: np.ndarray, folga: int) -> np.ndarray:
    """O Piper começa cada frase com um quarto de segundo de silêncio, que só atrasa a resposta."""
    com_som = np.flatnonzero(np.abs(audio) > 300)
    if not len(com_som):
        return audio
    return audio[max(0, com_som[0] - folga):com_som[-1] + folga]


class SaidaPipeWire:
    """Toca na saída padrão do usuário, no volume que ela já tem."""

    def __init__(self, taxa: int, alvo: str = "", exigir: bool = False) -> None:
        comando = ["pw-play", "--raw", "--rate", str(taxa), "--channels", "1", "--format", "s16",
                   "--latency", "40ms"]
        propriedades = 'node.name = "sputnik-fala" media.name = "Sputnik falando"'
        if alvo:
            comando += ["--target", alvo]
            if exigir:
                propriedades += " node.dont-fallback = true node.dont-move = true"
        self._processo = abrir(
            [*comando, "-P", f"{{ {propriedades} }}", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, bufsize=0,
        )

    def escrever(self, audio: np.ndarray) -> None:
        dados = memoryview(audio.astype("<i2").tobytes())
        while dados:
            dados = dados[self._processo.stdin.write(dados):]

    def terminar(self) -> None:
        self._processo.stdin.close()
        self._processo.wait()

    def matar(self) -> None:
        matar(self._processo)


class Fala:
    """Uma thread sintetiza e toca. `ao_mudar(True)` avisa que o som começou. `ao_mudar(False)`,
    que não há mais nada a dizer, e vem também quando a frase nem chegou a tocar."""

    def __init__(
        self,
        voz: Sintetizador,
        abrir_saida: Callable[[int], Saida],
        ao_mudar: Callable[[bool], None],
        pausa_s: float = 0.25,
    ) -> None:
        self._voz, self._abrir_saida, self._ao_mudar = voz, abrir_saida, ao_mudar
        self._pausa = np.zeros(int(voz.taxa * pausa_s), np.int16)
        self._fila: queue.Queue[tuple[int, str] | None] = queue.Queue()
        self._trava = threading.Lock()
        self._vez = 0  # muda a cada `calar`: o que é de uma vez anterior não toca
        self._saida: Saida | None = None
        self.ocupada = False  # tocando ou com algo na fila
        self._thread = threading.Thread(target=self._rodar, name="sputnik-fala", daemon=True)
        self._thread.start()

    def dizer(self, texto: str) -> None:
        prontas = frases(texto)
        with self._trava:
            for frase in prontas:
                self._fila.put((self._vez, frase))
                self.ocupada = True

    def calar(self) -> None:
        with self._trava:
            self._vez += 1
            saida = self._saida
        if saida:
            saida.matar()

    def encerrar(self) -> None:
        self.calar()
        self._fila.put(None)
        self._thread.join(5)

    def _vale(self, vez: int) -> bool:
        with self._trava:
            return vez == self._vez

    def _rodar(self) -> None:
        while (item := self._fila.get()) is not None:
            if self._vale(item[0]):
                try:
                    self._tocar(*item)
                except Exception:
                    log.exception("a fala falhou")
                self._largar_saida()
            with self._trava:
                acabou = self._fila.empty()
                if acabou:
                    self.ocupada = False
            if acabou:
                self._ao_mudar(False)

    def _tocar(self, vez: int, frase: str) -> None:
        """Toca num fluxo só as frases que já estiverem na fila."""
        while True:
            for audio in self._voz.sintetizar(frase):
                if self._saida is None and not self._ligar(vez):
                    return
                try:
                    self._saida.escrever(np.concatenate([audio, self._pausa]))
                except (OSError, ValueError):  # o processo fechou
                    if self._vale(vez):
                        log.warning("a saída de som fechou no meio da fala")
                    return
                if not self._vale(vez):
                    return
            with self._fila.mutex:
                proximo = self._fila.queue[0] if self._fila.queue else None
            if proximo is None or proximo[0] != vez:
                if self._saida:
                    self._saida.terminar()
                return
            frase = self._fila.get()[1]

    def _ligar(self, vez: int) -> bool:
        saida = self._abrir_saida(self._voz.taxa)
        with self._trava:
            vale = vez == self._vez
            if vale:
                self._saida = saida
        if not vale:
            saida.matar()
            return False
        self._ao_mudar(True)
        return True

    def _largar_saida(self) -> None:
        with self._trava:
            saida, self._saida = self._saida, None
        if saida:
            saida.matar()
