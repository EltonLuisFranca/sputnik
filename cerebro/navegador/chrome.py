"""Motor de reserva: um Chrome com perfil próprio, sem os logins da pessoa, controlado por um cano."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import os
import shutil
from pathlib import Path
from typing import Any

from cerebro.contratos import ErroDeFerramenta
from cerebro.ferramentas.processos import ambiente

from .canal import FECHOU, Canal, ErroDoNavegador

PROGRAMAS = ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser", "brave", "brave-browser", "microsoft-edge-stable")
_ROTEIRO = (Path(__file__).with_name("pagina.js")).read_text("utf-8")
_MUNDO = "sputnik"


class MotorChrome:
    def __init__(self, config: dict[str, Any], perfil: Path | None = None) -> None:
        dados = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
        self._perfil = perfil or dados / "sputnik/navegador"
        self._executavel = str(config.get("executavel") or "")
        self._extras = [str(x) for x in config.get("argumentos") or []]
        self._canal = Canal()
        self._sessoes: dict[str, str] = {}      # aba -> sessão do protocolo, na ordem em que surgiram
        self._aba = ""
        self._mundo: tuple[str, int] | None = None
        self._soltas: set[asyncio.Task] = set()
        self.aviso = ""

    @property
    def vivo(self) -> bool:
        return self._canal.vivo and bool(self._sessoes)

    def _programa(self) -> str:
        achado = shutil.which(self._executavel) if self._executavel else next((p for n in PROGRAMAS if (p := shutil.which(n))), None)
        if not achado:
            raise ErroDeFerramenta("Para navegar preciso do Chrome ou do Chromium, e não achei nenhum instalado.")
        return achado

    async def garantir(self) -> None:
        if self.vivo:
            return
        await self._canal.fechar()
        self._canal, self._sessoes, self._aba, self._mundo = Canal(), {}, "", None
        self._canal.ao_evento = self._evento
        self._perfil.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._perfil.chmod(0o700)
        await self._canal.abrir([
            self._programa(), f"--user-data-dir={self._perfil}", "--remote-debugging-pipe", "--no-first-run", "--no-default-browser-check",
            "--class=sputnik-navegador", "--ozone-platform-hint=auto", "--deny-permission-prompts", "--disable-session-crashed-bubble",
            # A placa de vídeo já está ocupada pelo modelo, e uma janela coberta não pode congelar no meio do trabalho.
            "--disable-gpu", "--disable-backgrounding-occluded-windows", "--disable-renderer-backgrounding",
            "--disable-background-timer-throttling", "--hide-crash-restore-bubble", *self._extras, "about:blank"], ambiente())
        await self._canal.mandar("Browser.setDownloadBehavior", behavior="deny")
        await self._canal.mandar("Target.setDiscoverTargets", discover=True)
        for _ in range(50):
            if self._sessoes:
                break
            await asyncio.sleep(0.1)
        else:
            raise ErroDoNavegador("O navegador abriu, mas não respondeu.")

    def _evento(self, metodo: str, dados: dict[str, Any], sessao: str) -> None:
        if metodo in ("Target.targetCreated", "Target.targetDestroyed"):
            info = dados.get("targetInfo") or {}
            if metodo.endswith("Destroyed"):
                self._sessoes.pop(dados.get("targetId", ""), None)
                if self._aba == dados.get("targetId"):
                    self._aba, self._mundo = next(reversed(self._sessoes), ""), None
            elif info.get("type") == "page" and not str(info.get("url", "")).startswith(("devtools:", "chrome-extension:")):
                self._solta(self._entrar(info["targetId"]))
        elif metodo == "Page.javascriptDialogOpening":
            # Um aviso só informa. Pergunta fica sem o "sim".
            aceita = dados.get("type") in ("alert", "beforeunload")
            if dados.get("type") != "beforeunload":
                self.aviso = f"A página mostrou um aviso: {str(dados.get('message'))[:300]}" + ("" if aceita else " (respondi que não)")
            self._solta(self._canal.mandar("Page.handleJavaScriptDialog", sessao, accept=aceita))
        elif metodo == "Browser.downloadWillBegin":
            self.aviso = "A página tentou baixar um arquivo, e eu não deixei."

    def _solta(self, corrotina: Any) -> None:
        async def rodar() -> None:
            with contextlib.suppress(ErroDeFerramenta):
                await corrotina
        tarefa = asyncio.ensure_future(rodar())
        self._soltas = {t for t in self._soltas if not t.done()} | {tarefa}

    async def _entrar(self, aba: str) -> None:
        sessao = (await self._canal.mandar("Target.attachToTarget", targetId=aba, flatten=True))["sessionId"]
        await self._canal.mandar("Page.enable", sessao)
        await self._canal.mandar("Emulation.setFocusEmulationEnabled", sessao, enabled=True)
        self._sessoes[aba] = sessao
        self._aba, self._mundo = aba, None      # aba nova: é para lá que o clique levou

    async def _mandar(self, metodo: str, limite_s: float = 15, **dados: Any) -> dict[str, Any]:
        if self._aba not in self._sessoes:
            raise ErroDoNavegador(FECHOU)
        return await self._canal.mandar(metodo, self._sessoes[self._aba], limite_s, **dados)

    async def js(self, chamada: str) -> Any:
        """Chama algo de pagina.js. A página pode ter mudado no meio: aí o mundo é refeito."""
        for tentativa in range(4):
            try:
                if not self._mundo or self._mundo[0] != self._aba:
                    quadro = (await self._mandar("Page.getFrameTree"))["frameTree"]["frame"]["id"]
                    aba = self._aba
                    contexto = (await self._mandar("Page.createIsolatedWorld", frameId=quadro, worldName=_MUNDO))["executionContextId"]
                    await self._mandar("Runtime.evaluate", expression=_ROTEIRO, contextId=contexto)
                    self._mundo = (aba, contexto)
                r = await self._mandar("Runtime.evaluate", expression=f"sputnik.{chamada}", contextId=self._mundo[1], returnByValue=True)
                if "exceptionDetails" in r:
                    raise ErroDoNavegador("Não consegui ler essa página.")
                return (r.get("result") or {}).get("value")
            except ErroDoNavegador as e:
                self._mundo = None
                if tentativa == 3 or str(e) == FECHOU:
                    raise
                await asyncio.sleep(0.4)

    async def ir(self, url: str) -> str:
        """O erro, se o site não abriu."""
        r = await self._mandar("Page.navigate", 25, url=url)
        self._mundo = None
        return "" if "ABORTED" in r.get("errorText", "") else r.get("errorText", "").removeprefix("net::")

    async def clicar(self, i: int, x: float, y: float) -> None:
        await self._mandar("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        for tipo in ("mousePressed", "mouseReleased"):
            await self._mandar("Input.dispatchMouseEvent", type=tipo, button="left", clickCount=1, x=x, y=y)

    async def digitar(self, i: int, texto: str) -> None:
        await self.js(f"limpar({i})")
        await self._mandar("Input.insertText", text=texto)

    async def enter(self, i: int) -> None:
        for tipo in ("keyDown", "keyUp"):
            await self._mandar("Input.dispatchKeyEvent", type=tipo, key="Enter", code="Enter", windowsVirtualKeyCode=13,
                               **({"text": "\r"} if tipo == "keyDown" else {}))

    async def voltar(self) -> bool:
        h = await self._mandar("Page.getNavigationHistory")
        if h["currentIndex"] < 1 or h["entries"][h["currentIndex"] - 1]["url"] == "about:blank":
            return False
        await self._mandar("Page.navigateToHistoryEntry", entryId=h["entries"][h["currentIndex"] - 1]["id"])
        self._mundo = None
        return True

    async def foto(self) -> bytes:
        return base64.b64decode((await self._mandar("Page.captureScreenshot", format="png"))["data"])

    async def fechar(self) -> None:
        for t in self._soltas:
            t.cancel()
        await self._canal.fechar()
        self._sessoes = {}

    encerrar = fechar
