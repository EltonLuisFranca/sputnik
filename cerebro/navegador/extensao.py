"""Motor da extensão: uma janela do Sputnik no navegador da própria pessoa (família do Firefox), com os logins dela.

A extensão fala com `sistema/ponte-navegador`, que o navegador inicia, e a ponte fala com o soquete daqui, numa pasta
que só a pessoa abre. A extensão só mexe nas abas que ela mesma abriu."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import shutil
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from cerebro.contratos import ErroDeFerramenta
from cerebro.ferramentas.acoes import _lancar

from .canal import FECHOU, LIMITE, ErroDoNavegador


class MotorExtensao:
    def __init__(self, config: dict[str, Any], soquete: Path | None = None) -> None:
        base = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "sputnik"
        self._soquete = soquete or base / "navegador.sock"
        self._programa = str(config.get("programa") or "")
        self._servidor: asyncio.Server | None = None
        self._escritor: asyncio.StreamWriter | None = None
        self._espera: dict[int, asyncio.Future] = {}
        self._numero = 0
        self._aberta = False
        self.aviso = ""

    @property
    def ligada(self) -> bool:
        return self._escritor is not None

    @property
    def vivo(self) -> bool:
        return self.ligada and self._aberta

    def aberto_em(self, classes: Iterable[str]) -> bool:
        nome = self._programa.removesuffix("-browser")
        return bool(nome) and any(c.casefold().startswith(nome) for c in classes)

    async def escutar(self) -> None:
        self._soquete.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._soquete.unlink(missing_ok=True)
        antes = os.umask(0o177)
        try:
            self._servidor = await asyncio.start_unix_server(self._chegou, self._soquete, limit=LIMITE)
        finally:
            os.umask(antes)

    async def _chegou(self, leitor: asyncio.StreamReader, escritor: asyncio.StreamWriter) -> None:
        if self._escritor:
            self._escritor.close()      # o navegador reiniciou: vale a ligação mais nova
        self._escritor, self._aberta = escritor, False
        try:
            while linha := await leitor.readline():
                m = json.loads(linha)
                if m.get("evento") == "fechou":
                    self._aberta = False
                elif f := self._espera.pop(m.get("id"), None):
                    if not f.done():
                        f.set_exception(ErroDoNavegador(str(m["erro"])[:200])) if "erro" in m else f.set_result(m.get("valor"))
        except (ValueError, OSError, asyncio.LimitOverrunError):
            pass
        finally:
            if self._escritor is escritor:
                self._escritor, self._aberta = None, False
                for f in self._espera.values():
                    if not f.done():
                        f.set_exception(ErroDoNavegador(FECHOU))
                self._espera.clear()
            escritor.close()

    async def _mandar(self, metodo: str, limite_s: float = 15, **dados: Any) -> Any:
        if not self._escritor:
            raise ErroDoNavegador(FECHOU)
        self._numero += 1
        numero, futuro = self._numero, asyncio.get_running_loop().create_future()
        self._espera[numero] = futuro
        try:
            self._escritor.write(json.dumps({"id": numero, "metodo": metodo, **dados}).encode() + b"\n")
            async with asyncio.timeout(limite_s):
                return await futuro
        except TimeoutError:
            raise ErroDoNavegador("A página não respondeu a tempo.") from None
        finally:
            self._espera.pop(numero, None)

    async def garantir(self) -> None:
        if self.vivo:
            return
        if not self.ligada:
            if not self._programa or not shutil.which(self._programa):
                raise ErroDeFerramenta("O navegador com a extensão do Sputnik não está aberto.")
            await _lancar([self._programa], "navegador")
            for _ in range(60):
                if self.ligada:
                    break
                await asyncio.sleep(0.25)
            else:
                raise ErroDeFerramenta("Abri o navegador, mas a extensão do Sputnik não respondeu. Ela está instalada e ligada?")
        await self._mandar("abrir_janela")
        self._aberta = True

    async def js(self, chamada: str) -> Any:
        for tentativa in range(4):
            try:
                return await self._mandar("js", codigo=f"sputnik.{chamada}")
            except ErroDoNavegador as e:        # a página estava trocando
                if tentativa == 3 or str(e) == FECHOU:
                    raise
                await asyncio.sleep(0.4)

    async def ir(self, url: str) -> str:
        return await self._mandar("ir", 25, url=url) or ""

    async def clicar(self, i: int, x: float, y: float) -> None:
        await self._mandar("clicar", item=i, x=x, y=y)

    async def digitar(self, i: int, texto: str) -> None:
        await self.js(f"digitar({i}, {json.dumps(texto)})")

    async def enter(self, i: int) -> None:
        await self.js(f"enter({i})")

    async def voltar(self) -> bool:
        return bool(await self._mandar("voltar"))

    async def foto(self) -> bytes:
        return base64.b64decode(str(await self._mandar("foto")).partition(",")[2])

    async def fechar(self) -> None:
        if self.vivo:
            with contextlib.suppress(ErroDeFerramenta):
                await self._mandar("fechar", 3)
        self._aberta = False

    async def encerrar(self) -> None:
        # A janela fica: é do navegador da pessoa, e ela pode estar lendo.
        if self._servidor:
            self._servidor.close()
            if self._escritor:
                self._escritor.close()
            self._soquete.unlink(missing_ok=True)
