"""Transcrição atrás de uma interface só: na placa (whisper.cpp) ou na CPU (faster-whisper)."""

from __future__ import annotations

import io
import logging
import os
import socket
import subprocess
import time
import wave
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx
import numpy as np

from .ajustes import TAXA, Ajustes
from .processo import abrir, matar

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Transcrito:
    texto: str
    confianca: float  # média do log da probabilidade: 0 é certeza
    dica: str = ""    # a que valia neste áudio: o modelo às vezes a repete no lugar da fala


class Transcritor(Protocol):
    rapido: bool  # dá conta de texto parcial durante a fala
    dica: str

    def esperar(self, nomes: Sequence[str]) -> None:
        """Os nomes que a pessoa pode dizer agora, somados aos do `config.toml`."""

    def carregar(self) -> None: ...
    def transcrever(self, audio: np.ndarray) -> Transcrito:
        """Áudio int16, 16 kHz. Bloqueia: chame fora da leitura do microfone."""

    def encerrar(self) -> None: ...


def _media(pares: list[tuple[float, int]]) -> float:
    peso = sum(n for _, n in pares)
    return sum(c * n for c, n in pares) / peso if peso else -10.0


def _sem_repetir(nomes: Sequence[str], palavras: tuple[str, ...]) -> list[str]:
    fixas = {p.casefold() for p in palavras}
    return [*(n for n in nomes if n.casefold() not in fixas), *palavras]


class WhisperCpp:
    """`whisper-server` do whisper.cpp, num processo filho que só escuta em 127.0.0.1. O áudio vai
    e volta pela memória."""

    rapido = True

    def __init__(self, programa: Path, modelo: Path, palavras: tuple[str, ...]) -> None:
        self._programa, self._modelo, self._palavras = programa, modelo, palavras
        self.esperar(())
        self._processo: subprocess.Popen[bytes] | None = None
        self._cliente: httpx.Client | None = None
        self._fechado = False

    def esperar(self, nomes: Sequence[str]) -> None:
        # Uma frase em português rende mais que a lista solta, e sem verbo de comando não vira um
        # pedido inventado quando o modelo a repete. O modelo dá mais peso ao fim: ali vão os do config.
        todos = _sem_repetir(nomes, self._palavras)
        self.dica = f"Oi, Sputnik. Aqui eu uso {', '.join(todos)}." if todos else ""

    def carregar(self) -> None:
        if self._fechado:
            raise RuntimeError("a transcrição foi encerrada")
        self._largar()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            porta = s.getsockname()[1]
        self._processo = abrir(
            [str(self._programa), "-m", str(self._modelo), "--host", "127.0.0.1",
             "--port", str(porta), "-l", "pt", "-nt", "-nlp", "-sns", "-t", "4"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        # trust_env=False: o áudio nunca passa por um proxy configurado no ambiente.
        self._cliente = httpx.Client(
            base_url=f"http://127.0.0.1:{porta}", timeout=15, trust_env=False
        )
        limite = time.monotonic() + 60
        while time.monotonic() < limite:
            if self._processo.poll() is not None:
                raise RuntimeError("o whisper-server não abriu")
            try:
                if self._cliente.get("/health").is_success:
                    break
            except httpx.TransportError:
                pass
            time.sleep(0.1)
        else:
            self._largar()
            raise RuntimeError("o whisper-server não respondeu")
        self._pedir(np.zeros(TAXA, np.int16))  # a primeira vez compila os programas da placa

    def transcrever(self, audio: np.ndarray) -> Transcrito:
        if self._processo is None or self._processo.poll() is not None:
            self.carregar()
        try:
            return self._pedir(audio)
        except httpx.TransportError:
            self.carregar()
            return self._pedir(audio)

    def _pedir(self, audio: np.ndarray) -> Transcrito:
        arquivo = io.BytesIO()
        with wave.open(arquivo, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(TAXA)
            w.writeframes(audio.astype("<i2").tobytes())
        dica = self.dica        # pode mudar durante o pedido
        # Sem `audio_ctx`: encurtar o contexto é mais rápido, mas o modelo entra em laço.
        resposta = self._cliente.post(
            "/inference",
            files={"file": ("fala.wav", arquivo.getvalue())},
            data={"response_format": "verbose_json", "temperature": "0", "temperature_inc": "0",
                  "prompt": dica},
        )
        resposta.raise_for_status()
        partes = resposta.json().get("segments", [])
        return Transcrito(
            " ".join(p["text"].strip() for p in partes).strip(),
            _media([(p.get("avg_logprob", 0.0), max(1, len(p.get("tokens", ())))) for p in partes]),
            dica,
        )

    def encerrar(self) -> None:
        self._fechado = True  # um pedido em curso não pode abrir o servidor de novo
        self._largar()

    def _largar(self) -> None:
        if self._cliente:
            self._cliente.close()
            self._cliente = None
        if self._processo:
            matar(self._processo, gentil=True)
            self._processo = None


class FasterWhisper:
    rapido = False

    def __init__(self, modelo: Path, palavras: tuple[str, ...]) -> None:
        self._caminho, self._palavras = modelo, palavras
        self._modelo = None
        self.esperar(())

    def esperar(self, nomes: Sequence[str]) -> None:
        self.dica = ", ".join(("Sputnik", *_sem_repetir(nomes, self._palavras)))

    def carregar(self) -> None:
        from faster_whisper import WhisperModel

        self._modelo = WhisperModel(
            str(self._caminho), device="cpu", compute_type="int8",
            cpu_threads=min(8, os.cpu_count() or 4), local_files_only=True,
        )
        self.transcrever(np.zeros(TAXA, np.int16))

    def transcrever(self, audio: np.ndarray) -> Transcrito:
        dica = self.dica
        partes, _ = self._modelo.transcribe(
            audio.astype(np.float32) / 32768, language="pt", beam_size=1, temperature=0.0,
            hotwords=dica, condition_on_previous_text=False, without_timestamps=True,
        )
        partes = [p for p in partes if p.no_speech_prob < 0.6 or p.avg_logprob > -0.5]
        return Transcrito(
            " ".join(p.text.strip() for p in partes).strip(),
            _media([(p.avg_logprob, max(1, len(p.tokens))) for p in partes]),
            dica,
        )

    def encerrar(self) -> None:
        self._modelo = None


def criar_transcritor(a: Ajustes) -> Transcritor:
    """No automático, usa a placa se o programa e o modelo estiverem lá. Senão, a CPU."""
    programa, modelo = a.programa_whisper, a.modelo(a.modelo_placa)
    tem_placa = programa.is_file() and modelo.is_file()
    if a.transcricao == "whisper.cpp" or (a.transcricao == "auto" and tem_placa):
        if not tem_placa:
            raise FileNotFoundError(f"falta {programa if modelo.is_file() else modelo}")
        return WhisperCpp(programa, modelo, a.palavras)
    if a.transcricao not in ("auto", "faster-whisper"):
        raise ValueError(f"transcrição desconhecida: {a.transcricao}")
    if not (modelo := a.modelo(a.modelo_cpu)).is_dir():
        raise FileNotFoundError(f"falta {modelo}")
    return FasterWhisper(modelo, a.palavras)
