"""Leitura do microfone pelo `pw-record`, num processo filho. Mudo = matar o processo."""

from __future__ import annotations

import os
import select
import subprocess
import time
from typing import Protocol

import numpy as np

from .ajustes import BLOCO, TAXA
from .processo import abrir, matar

_BYTES = BLOCO * 2


class Fonte(Protocol):
    def ler(self) -> np.ndarray | None:
        """Próximo bloco de 512 amostras int16, ou None quando a fonte acabou ou emudeceu."""

    def fechar(self) -> None: ...


class Montador:
    """Junta leituras parciais até completar um bloco."""

    def __init__(self) -> None:
        self._sobra = bytearray()

    def juntar(self, dados: bytes) -> None:
        self._sobra += dados

    def bloco(self) -> np.ndarray | None:
        if len(self._sobra) < _BYTES:
            return None
        pronto = np.frombuffer(bytes(self._sobra[:_BYTES]), "<i2")
        del self._sobra[:_BYTES]
        return pronto


class FontePipeWire:
    """`exigir` impede que o PipeWire troque o alvo por outra fonte quando ele não existe."""

    def __init__(self, alvo: str = "", exigir: bool = False, espera_s: float = 2.0) -> None:
        # Sem o `stdbuf`, o pw-record guarda 4096 bytes (128 ms) antes de escrever, e a onda anda aos
        # solavancos.
        comando = [
            "stdbuf", "-o0", "pw-record", "--raw", "--rate", str(TAXA), "--channels", "1", "--format", "s16",
            "--latency", "10ms",
        ]
        propriedades = {"node.name": "sputnik-escuta", "media.name": "Sputnik ouvindo"}
        if alvo:
            comando += ["--target", alvo]
            if exigir:
                propriedades |= {"node.dont-fallback": "true", "node.dont-move": "true"}
        lista = " ".join(f'{k} = "{v}"' for k, v in propriedades.items())
        self._processo = abrir(
            [*comando, "-P", f"{{ {lista} }}", "-"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0,
        )
        self._espera_s = espera_s
        self._montador = Montador()

    def ler(self) -> np.ndarray | None:
        saida = self._processo.stdout
        limite = time.monotonic() + self._espera_s
        while (pronto := self._montador.bloco()) is None:
            falta = limite - time.monotonic()
            # Dispositivo que some costuma deixar o processo vivo e calado: também conta como fim.
            if falta <= 0 or not select.select([saida], [], [], falta)[0]:
                return None
            dados = os.read(saida.fileno(), 65536)
            if not dados:
                return None
            self._montador.juntar(dados)
        return pronto

    def fechar(self) -> None:
        """Pode vir de outra thread: a leitura pendente termina com o fim do processo."""
        matar(self._processo)
