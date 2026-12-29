"""Fica sabendo quando um Claude Code aberto no terminal terminou, ou parou esperando autorização.

O Claude chama um gancho (`Stop`, `Notification`) que só grava um arquivo na pasta de execução da pessoa; aqui a
pasta é olhada de tempos em tempos. O gancho entra por `--settings`, só naquela execução: a configuração dela não muda."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shlex
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from cerebro.ferramentas.janelas import abertas

log = logging.getLogger(__name__)

OLHAR_S = 1.5
ESQUECER_S = 24 * 3600
RESPOSTA = 4000


@dataclass
class Pedido:
    id: str
    projeto: str
    tarefa: str
    por_voz: bool
    quando: float
    janela: str = ""        # endereço no Hyprland
    contado: bool = False


class Avisos:
    def __init__(self, por_voz: Callable[[], bool] = lambda: False) -> None:
        self.por_voz = por_voz

    @property
    def pasta(self) -> Path:
        base = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "sputnik/claude"
        base.mkdir(mode=0o700, parents=True, exist_ok=True)
        return base

    def novo(self, projeto: str, tarefa: str) -> Pedido:
        p = Pedido(uuid.uuid4().hex[:12], projeto, tarefa[:300], self.por_voz(), time.time())
        self.guardar(p)
        return p

    def guardar(self, p: Pedido) -> None:
        arquivo = self.pasta / f"{p.id}.pedido"
        with os.fdopen(os.open(arquivo, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump(asdict(p), f)

    def ajustes(self, p: Pedido) -> str:
        """O `--settings` desta execução."""
        def gancho(fim: str) -> list[dict]:
            alvo = shlex.quote(str(self.pasta / p.id))
            # Grava de lado e troca o nome: quem olha a pasta nunca vê um arquivo pela metade.
            return [{"type": "command", "timeout": 5,
                     "command": f"umask 077; cat > {alvo}.$$.parte && mv {alvo}.$$.parte {alvo}.$$.{fim}"}]
        return json.dumps({"hooks": {"Stop": [{"hooks": gancho("fim")}],
                                     "Notification": [{"matcher": "permission_prompt", "hooks": gancho("espera")}]}})

    def _ler(self, id_: str) -> Pedido | None:
        try:
            return Pedido(**json.loads((self.pasta / f"{id_}.pedido").read_text()))
        except (OSError, ValueError, TypeError):
            return None

    async def _na_frente(self, p: Pedido) -> bool:
        janelas = await abertas() if p.janela else None
        return bool(janelas and janelas[0].endereco == p.janela)

    async def olhar(self, ao_terminar: Callable[[Pedido, str], None], ao_esperar: Callable[[Pedido], None]) -> None:
        for arquivo in sorted(self.pasta.iterdir(), key=lambda a: a.name):
            tipo = arquivo.suffix
            if tipo == ".pedido" or tipo == ".parte":
                if time.time() - arquivo.stat().st_mtime > ESQUECER_S:
                    arquivo.unlink(missing_ok=True)
                continue
            try:
                dados = json.loads(arquivo.read_text())
            except (OSError, ValueError):
                dados = {}
            arquivo.unlink(missing_ok=True)
            p = self._ler(arquivo.name.split(".", 1)[0])
            if not p or not isinstance(dados, dict):
                continue
            if tipo == ".espera":
                if not await self._na_frente(p):
                    ao_esperar(p)
            elif tipo == ".fim" and not dados.get("background_tasks"):      # com trabalho no fundo, ele ainda volta
                # A primeira vez é o pedido que o Sputnik fez. Depois a pessoa conversa por lá: só interessa se ela saiu.
                if p.contado and await self._na_frente(p):
                    continue
                p.contado = True
                self.guardar(p)
                ao_terminar(p, str(dados.get("last_assistant_message") or "").strip()[:RESPOSTA])

    async def vigiar(self, ao_terminar: Callable[[Pedido, str], None], ao_esperar: Callable[[Pedido], None],
                     dormir: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        while True:
            try:
                await self.olhar(ao_terminar, ao_esperar)
            except Exception as e:
                log.error("não deu para ver os avisos do Claude: %s", type(e).__name__)
            await dormir(OLHAR_S)
