"""Socket local entre o cérebro e o card: um objeto JSON por linha, em UTF-8."""

from __future__ import annotations

import asyncio
import fcntl
import json
import logging
import os
import stat
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger("sputnik.servidor")

LINHA_MAXIMA = 256 * 1024
# Um cliente que não lê nada é desligado, e ao voltar pede `sincronizar`: nenhuma mensagem se perde
# em silêncio, e a memória não cresce sem fim.
PENDENTE_MAXIMO = 8 * 1024 * 1024

Mensagem = dict[str, Any]


class JaRodando(RuntimeError):
    pass


def codificar(msg: Mensagem) -> bytes:
    return json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8", "replace") + b"\n"


class SeparadorDeLinhas:
    """Junta pedaços até formar linhas. Linha grande demais é descartada inteira."""

    def __init__(self, maximo: int = LINHA_MAXIMA):
        self.maximo = maximo
        self._resto = b""
        self._descartando = False

    def alimentar(self, dados: bytes) -> list[bytes]:
        *linhas, resto = (self._resto + dados).split(b"\n")
        prontas = []
        for linha in linhas:
            if self._descartando:
                self._descartando = False
            elif len(linha) > self.maximo:
                log.warning("mensagem grande demais ignorada")
            elif linha.strip():
                prontas.append(linha)
        if len(resto) > self.maximo:
            if not self._descartando:
                log.warning("mensagem grande demais ignorada")
            self._descartando, resto = True, b""
        self._resto = b"" if self._descartando else resto
        return prontas


class Cliente:
    def __init__(self, escritor: asyncio.StreamWriter):
        self._escritor = escritor
        self._fila: deque[bytes] = deque()
        self._pendente = 0
        self._onda: bytes | None = None
        self._acordar = asyncio.Event()
        # Pouca folga no sistema: com o card lento, a onda nova substitui a velha aqui.
        escritor.transport.set_write_buffer_limits(high=16 * 1024)

    def enviar(self, msg: Mensagem) -> None:
        dados = codificar(msg)
        if msg.get("t") == "onda":
            self._onda = dados
        else:
            self._fila.append(dados)
            self._pendente += len(dados)
            if self._pendente > PENDENTE_MAXIMO:
                log.warning("cliente parado há muito tempo: desligado")
                self._escritor.transport.abort()
                self._fila.clear()
                self._pendente = 0
        self._acordar.set()

    async def escrever(self) -> None:
        while True:
            await self._acordar.wait()
            self._acordar.clear()
            while self._fila or self._onda:
                if self._fila:
                    dados = self._fila.popleft()
                    self._pendente -= len(dados)
                else:
                    dados, self._onda = self._onda or b"", None
                self._escritor.write(dados)
                await self._escritor.drain()


class Servidor:
    def __init__(self, pasta: Path, ao_receber: Callable[[Mensagem, Cliente], None],
                 ao_conectar: Callable[[Cliente], None] | None = None):
        self.pasta = pasta
        self.caminho = pasta / "cerebro.sock"
        self._ao_receber = ao_receber
        self._ao_conectar = ao_conectar
        self._clientes: set[Cliente] = set()
        self._conexoes: set[asyncio.Task] = set()
        self._servidor: asyncio.Server | None = None
        self._trava: int | None = None

    async def iniciar(self) -> None:
        self.pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.pasta.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise RuntimeError("a pasta do socket não pertence a este usuário")
        self.pasta.chmod(0o700)
        self._trava = os.open(self.pasta / "cerebro.lock", os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(self._trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(self._trava)
            self._trava = None
            raise JaRodando("o cérebro do Sputnik já está rodando") from None
        # Com a trava na mão, um socket que sobrou é de um processo que morreu.
        self.caminho.unlink(missing_ok=True)
        self._servidor = await asyncio.start_unix_server(self._atender, self.caminho)
        self.caminho.chmod(0o600)

    async def encerrar(self) -> None:
        if self._servidor:
            self._servidor.close()
        for c in list(self._conexoes):
            c.cancel()
        await asyncio.gather(*self._conexoes, return_exceptions=True)
        if self._trava is not None:
            self.caminho.unlink(missing_ok=True)
            os.close(self._trava)
            self._trava = None

    def transmitir(self, msg: Mensagem) -> None:
        for c in self._clientes:
            c.enviar(msg)

    @property
    def clientes(self) -> int:
        return len(self._clientes)

    async def _atender(self, leitor: asyncio.StreamReader, escritor: asyncio.StreamWriter) -> None:
        eu = asyncio.current_task()
        assert eu is not None
        self._conexoes.add(eu)
        cliente = Cliente(escritor)
        envio = asyncio.create_task(cliente.escrever())
        self._clientes.add(cliente)
        linhas = SeparadorDeLinhas()
        try:
            if self._ao_conectar:
                self._ao_conectar(cliente)
            while dados := await leitor.read(65536):
                for linha in linhas.alimentar(dados):
                    self._entregar(linha, cliente)
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            self._clientes.discard(cliente)
            self._conexoes.discard(eu)
            envio.cancel()
            await asyncio.gather(envio, return_exceptions=True)
            escritor.close()

    def _entregar(self, linha: bytes, cliente: Cliente) -> None:
        try:
            msg = json.loads(linha)
        except (ValueError, RecursionError):
            log.warning("mensagem ilegível ignorada")
            return
        if not isinstance(msg, dict) or not isinstance(msg.get("t"), str):
            log.warning("mensagem sem tipo ignorada")
            return
        try:
            self._ao_receber(msg, cliente)
        except Exception as e:  # uma mensagem ruim não pode derrubar o cérebro
            log.error("falha ao tratar a mensagem %.30r: %s", msg["t"], type(e).__name__)
