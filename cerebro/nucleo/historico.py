"""Histórico da conversa, só em texto, com limite de tamanho. Áudio nunca é gravado."""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from pathlib import Path

from cerebro.nucleo.tarefas import gravar_privado

log = logging.getLogger("sputnik.historico")


class Historico:
    def __init__(self, arquivo: Path, *, guardar: bool = True, limite_kb: int = 1024):
        self.arquivo = arquivo
        self._guardar = guardar
        self._limite = max(1, limite_kb) * 1024

    def anotar(self, quem: str, texto: str) -> None:
        if not self._guardar or not texto:
            return
        linha = json.dumps({"quando": datetime.now().astimezone().isoformat(timespec="seconds"),
                            "quem": quem, "texto": texto}, ensure_ascii=False) + "\n"
        try:
            self.arquivo.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(self.arquivo, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "ab") as a:
                a.write(linha.encode("utf-8", "replace"))
                tamanho = a.tell()
            if tamanho > self._limite:
                self._aparar()
        except OSError as e:
            log.error("não deu para gravar o histórico: %s", type(e).__name__)

    def _aparar(self) -> None:
        """Fica com a metade mais nova, em linhas inteiras."""
        fim = self.arquivo.read_bytes()[-self._limite // 2:]
        gravar_privado(self.arquivo, fim[fim.find(b"\n") + 1:].decode("utf-8", "replace"))

    def apagar(self) -> None:
        self.arquivo.unlink(missing_ok=True)
