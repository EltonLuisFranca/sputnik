"""Processos filhos que não sobrevivem ao cérebro."""

from __future__ import annotations

import shutil
import subprocess
from typing import Any


def abrir(comando: list[str], **opcoes: Any) -> subprocess.Popen[bytes]:
    """O `setpriv` encerra o filho quando quem o criou morre, mesmo com SIGKILL.

    O sinal acompanha a *thread* que abriu o processo: abra a partir de uma que dure tanto quanto
    ele.
    """
    if setpriv := shutil.which("setpriv"):
        comando = [setpriv, "--pdeathsig", "TERM", "--", *comando]
    return subprocess.Popen(comando, **opcoes)


def matar(processo: subprocess.Popen[bytes], gentil: bool = False) -> None:
    if processo.poll() is None:
        if gentil:
            processo.terminate()
            try:
                processo.wait(2)
                return
            except subprocess.TimeoutExpired:
                pass
        processo.kill()
    processo.wait()
