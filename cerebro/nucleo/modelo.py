"""Conversa com o modelo de linguagem. O resto do cérebro só conhece `Modelo.gerar`."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from cerebro.contratos import Ferramenta
from cerebro.nucleo.filtro import Chamada, Separador

log = logging.getLogger("sputnik.modelo")

AO_VIVO, FUNDO = 0, 1       # prioridades: a conversa passa na frente das tarefas


class ErroDoModelo(Exception):
    """O servidor respondeu, mas não vai dar certo tentando de novo. Mensagem para a pessoa."""


class ServidorForaDoAr(Exception):
    pass


@dataclass
class Geracao:
    texto: str = ""
    chamadas: list[Chamada] = field(default_factory=list)
    malformada: bool = False    # tentou chamar uma ferramenta e escreveu errado


class Modelo(Protocol):
    async def gerar(self, mensagens: list[dict[str, Any]], ferramentas: Sequence[Ferramenta] = (), *,
                    prioridade: int = AO_VIVO, ao_texto: Callable[[str], None] | None = None) -> Geracao: ...


class Fila:
    """Vagas no servidor de modelos. Quem conversa ao vivo toma a vaga de uma tarefa de fundo, que
    recomeça a geração depois."""

    def __init__(self, vagas: int = 1):
        self._livres = max(1, vagas)
        self._espera: list[tuple[int, int, asyncio.Future]] = []
        self._ordem = 0
        self._cedem: list[Callable[[], None]] = []

    @asynccontextmanager
    async def vaga(self, prioridade: int, ceder: Callable[[], None] | None = None):
        await self._entrar(prioridade)
        if ceder:
            self._cedem.append(ceder)
        try:
            yield
        finally:
            if ceder and ceder in self._cedem:
                self._cedem.remove(ceder)
            self._sair()

    async def _entrar(self, prioridade: int) -> None:
        if self._livres > 0 and not self._espera:
            self._livres -= 1
            return
        self._ordem += 1
        futuro = asyncio.get_running_loop().create_future()
        item = (prioridade, self._ordem, futuro)
        self._espera.append(item)
        if prioridade == AO_VIVO and self._cedem:
            self._cedem.pop()()
        try:
            await futuro
        except asyncio.CancelledError:
            if item in self._espera:
                self._espera.remove(item)
            else:
                self._sair()        # a vaga já era nossa
            raise

    def _sair(self) -> None:
        self._espera = [e for e in self._espera if not e[2].done()]
        if self._espera:
            proximo = min(self._espera, key=lambda e: e[:2])
            self._espera.remove(proximo)
            proximo[2].set_result(None)
        else:
            self._livres += 1


def descrever_ferramenta(f: Ferramenta) -> dict[str, Any]:
    return {"type": "function",
            "function": {"name": f.nome, "description": f.descricao, "parameters": f.parametros}}


class Ollama:
    def __init__(self, config: dict[str, Any], transporte: httpx.AsyncBaseTransport | None = None):
        self._c = config
        self.nome = config["nome"]
        self._http = httpx.AsyncClient(
            base_url=config["servidor"], transport=transporte, trust_env=False,
            timeout=httpx.Timeout(config["limite_s"], connect=3))
        self._fila = Fila(int(config["simultaneos"]))
        self._capacidades: frozenset[str] | None = None

    async def encerrar(self) -> None:
        await self._http.aclose()

    async def verificar(self) -> frozenset[str]:
        """Confere se o servidor responde e o que o modelo sabe fazer, sem confiar no nome dele."""
        try:
            r = await self._http.post("/api/show", json={"model": self.nome}, timeout=10)
        except httpx.HTTPError as e:
            self._capacidades = None
            raise ServidorForaDoAr from e
        if r.status_code == 404:
            raise ErroDoModelo(f"O modelo {self.nome} não está instalado no Ollama")
        if r.status_code != 200:
            raise ServidorForaDoAr
        capacidades = frozenset(r.json().get("capabilities") or ())
        if "tools" not in capacidades:
            raise ErroDoModelo(f"O modelo {self.nome} não sabe usar ferramentas")
        self._capacidades = capacidades
        return capacidades

    async def aquecer(self) -> None:
        """Carrega o modelo antes do primeiro pedido, com o mesmo contexto que será usado."""
        try:
            await self._http.post("/api/generate", json={
                "model": self.nome, "keep_alive": self._c["manter_carregado"],
                "options": {"num_ctx": self._c["contexto"]}})
        except httpx.HTTPError:
            pass        # quem percebe a queda é o próximo pedido ou a vigia

    async def gerar(self, mensagens: list[dict[str, Any]], ferramentas: Sequence[Ferramenta] = (), *,
                    prioridade: int = AO_VIVO, ao_texto: Callable[[str], None] | None = None) -> Geracao:
        if self._capacidades is None:
            await self.verificar()
        corpo = self._corpo(mensagens, ferramentas, prioridade)
        nomes = [f.nome for f in ferramentas]
        if prioridade == AO_VIVO:
            async with self._fila.vaga(prioridade):
                return await self._pedir(corpo, nomes, ao_texto)
        while True:     # uma tarefa pode perder a vaga para a conversa e recomeçar
            pedido: asyncio.Task[Geracao] | None = None
            cedeu = False

            def ceder() -> None:
                nonlocal cedeu
                cedeu = True
                if pedido:
                    pedido.cancel()

            async with self._fila.vaga(prioridade, ceder):
                pedido = asyncio.create_task(self._pedir(corpo, nomes, ao_texto))
                try:
                    return await pedido
                except asyncio.CancelledError:
                    if not cedeu or not pedido.cancelled() or _me_cancelaram():
                        pedido.cancel()
                        raise

    def _corpo(self, mensagens: list[dict], ferramentas: Sequence[Ferramenta], prioridade: int) -> dict:
        corpo: dict[str, Any] = {
            "model": self.nome, "messages": mensagens, "stream": True,
            "keep_alive": self._c["manter_carregado"],
            "options": {"num_ctx": self._c["contexto"], "temperature": self._c["temperatura"],
                        "num_predict": self._c["maximo_conversa" if prioridade == AO_VIVO else "maximo_tarefas"]},
        }
        if ferramentas:
            corpo["tools"] = [descrever_ferramenta(f) for f in ferramentas]
        if "thinking" in (self._capacidades or ()):
            modo = self._c["raciocinio_conversa" if prioridade == AO_VIVO else "raciocinio_tarefas"]
            corpo["think"] = modo == "ligado"
            if modo == "suprimido":
                corpo["messages"] = [*mensagens, {"role": "assistant", "content": "<think>\n\n</think>\n\n"}]
        return corpo

    async def _pedir(self, corpo: dict, nomes: list[str], ao_texto: Callable[[str], None] | None) -> Geracao:
        separador = Separador(nomes)
        g = Geracao()

        def mostrar(texto: str) -> None:
            if texto:
                g.texto += texto
                if ao_texto:
                    ao_texto(texto)

        try:
            async with self._http.stream("POST", "/api/chat", json=corpo) as r:
                if r.status_code != 200:
                    raise _erro(r.status_code, (await r.aread())[:2000].decode("utf-8", "replace"))
                async for linha in r.aiter_lines():
                    if not linha:
                        continue
                    dado = json.loads(linha)
                    if dado.get("error"):
                        raise _erro(500, str(dado["error"]))
                    msg = dado.get("message") or {}
                    # msg["thinking"] é o raciocínio: nunca sai daqui.
                    mostrar(separador.alimentar(msg.get("content") or ""))
                    for c in msg.get("tool_calls") or ():
                        f = c.get("function") or {}
                        argumentos = f.get("arguments")
                        g.chamadas.append(Chamada(str(f.get("name")),
                                                  argumentos if isinstance(argumentos, dict) else {}))
        except (httpx.HTTPError, httpx.StreamError, json.JSONDecodeError) as e:
            raise ServidorForaDoAr from e
        mostrar(separador.terminar())
        g.chamadas += separador.chamadas
        g.malformada = separador.malformada and not g.chamadas
        g.texto = g.texto.strip()
        return g


def _me_cancelaram() -> bool:
    eu = asyncio.current_task()
    return bool(eu and eu.cancelling())


def _erro(status: int, texto: str) -> Exception:
    baixo = texto.lower()
    if "memory" in baixo or "vram" in baixo:
        return ErroDoModelo("Falta memória na placa de vídeo para este modelo. Escolha um menor")
    if status == 404:
        return ErroDoModelo("O modelo configurado não está instalado no Ollama")
    if status in (502, 503, 504):
        return ServidorForaDoAr()
    log.error("o servidor de modelos respondeu %s", status)
    return ErroDoModelo("O servidor de modelos não conseguiu responder")
