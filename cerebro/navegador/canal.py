"""Fala com o Chrome pelo protocolo DevTools, por um cano entre os dois processos.

Um cano, e não uma porta: nenhum outro programa nem página consegue se ligar a ele."""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import os
from collections.abc import Callable
from typing import Any

from cerebro.contratos import ErroDeFerramenta

LIMITE = 64 * 1024 * 1024       # uma foto da página cabe numa mensagem só
FECHOU = "O navegador foi fechado."


class ErroDoNavegador(ErroDeFerramenta):
    pass


class Canal:
    def __init__(self) -> None:
        self.processo: asyncio.subprocess.Process | None = None
        self.ao_evento: Callable[[str, dict[str, Any], str], None] = lambda metodo, dados, sessao: None
        self._espera: dict[int, asyncio.Future] = {}
        self._numero = 0
        self._escrita: asyncio.WriteTransport | None = None
        self._leitor: asyncio.Task | None = None

    @property
    def vivo(self) -> bool:
        return bool(self.processo and self.processo.returncode is None and self._leitor and not self._leitor.done())

    async def abrir(self, comando: list[str], ambiente: dict[str, str]) -> None:
        canos = [*os.pipe(), *os.pipe()]
        # Longe de 3 e 4, que são os números que o Chrome espera.
        entra, nos_escrevemos, nos_lemos, sai = altos = [fcntl.fcntl(f, fcntl.F_DUPFD_CLOEXEC, 10) for f in canos]
        for f in canos:
            os.close(f)
        try:
            self.processo = await asyncio.create_subprocess_exec(
                "sh", "-c", f'exec 3<&{entra} 4>&{sai} {entra}<&- {sai}>&-; exec "$@"', "sh", *comando,
                pass_fds=(entra, sai), env=ambiente, start_new_session=True, stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        except BaseException:
            for f in altos:
                os.close(f)
            raise
        os.close(entra)
        os.close(sai)
        laco = asyncio.get_running_loop()
        leitor = asyncio.StreamReader(limit=LIMITE)
        await laco.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(leitor), os.fdopen(nos_lemos, "rb", 0))
        self._escrita, _ = await laco.connect_write_pipe(asyncio.BaseProtocol, os.fdopen(nos_escrevemos, "wb", 0))
        self._leitor = asyncio.create_task(self._ler(leitor))

    async def _ler(self, leitor: asyncio.StreamReader) -> None:
        try:
            while True:
                m = json.loads((await leitor.readuntil(b"\0"))[:-1])
                if "id" in m:
                    if (f := self._espera.pop(m["id"], None)) and not f.done():
                        if "error" in m:
                            f.set_exception(ErroDoNavegador(str(m["error"].get("message", ""))[:200]))
                        else:
                            f.set_result(m.get("result") or {})
                elif "method" in m:
                    self.ao_evento(m["method"], m.get("params") or {}, m.get("sessionId", ""))
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError, OSError):
            pass
        finally:
            for f in self._espera.values():
                if not f.done():
                    f.set_exception(ErroDoNavegador(FECHOU))
            self._espera.clear()

    async def mandar(self, metodo: str, sessao: str = "", limite_s: float = 15, **dados: Any) -> dict[str, Any]:
        if not self.vivo or not self._escrita:
            raise ErroDoNavegador(FECHOU)
        self._numero += 1
        numero, futuro = self._numero, asyncio.get_running_loop().create_future()
        self._espera[numero] = futuro
        m = {"id": numero, "method": metodo, "params": dados} | ({"sessionId": sessao} if sessao else {})
        self._escrita.write(json.dumps(m).encode() + b"\0")
        try:
            async with asyncio.timeout(limite_s):
                return await futuro
        except TimeoutError:
            raise ErroDoNavegador("A página não respondeu a tempo.") from None
        finally:
            self._espera.pop(numero, None)

    async def fechar(self) -> None:
        p = self.processo
        if p and p.returncode is None:
            with contextlib.suppress(ErroDeFerramenta):
                await self.mandar("Browser.close", limite_s=3)      # assim ele grava os logins
            for encerrar in (None, p.terminate, p.kill):
                if encerrar:
                    with contextlib.suppress(ProcessLookupError):
                        encerrar()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(p.wait(), 4)
                    break
        if self._leitor:
            self._leitor.cancel()
        if self._escrita:
            self._escrita.close()
        self.processo = None
