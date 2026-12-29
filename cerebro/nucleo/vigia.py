"""Percebe quando o servidor de modelos cai, avisa uma vez e volta sozinho."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from cerebro.contratos import Ferramenta
from cerebro.nucleo.modelo import AO_VIVO, ErroDoModelo, Geracao, Ollama, ServidorForaDoAr

log = logging.getLogger("sputnik.vigia")

ESPERAS = (2, 4, 8, 15, 30, 60)


class Vigia:
    """Tem a mesma interface do modelo. A conversa recebe o erro na hora; as tarefas esperam a volta."""

    def __init__(self, modelo: Ollama, *, ao_cair: Callable[[str], None], ao_voltar: Callable[[], Awaitable[None]],
                 esperas: Sequence[float] = ESPERAS):
        self._modelo = modelo
        self._ao_cair = ao_cair
        self._ao_voltar = ao_voltar
        self._esperas = esperas
        self._no_ar = asyncio.Event()
        self._no_ar.set()
        self._caiu = asyncio.Event()
        self._ja = asyncio.Event()

    @property
    def no_ar(self) -> bool:
        return self._no_ar.is_set()

    def tentar_agora(self) -> None:
        self._ja.set()

    def caiu(self) -> None:
        self._no_ar.clear()
        self._caiu.set()

    async def gerar(self, mensagens: list[dict[str, Any]], ferramentas: Sequence[Ferramenta] = (), *,
                    prioridade: int = AO_VIVO, ao_texto: Callable[[str], None] | None = None,
                    pensar: bool = False) -> Geracao:
        while True:
            if prioridade != AO_VIVO:
                await self._no_ar.wait()
            try:
                return await self._modelo.gerar(mensagens, ferramentas, prioridade=prioridade, ao_texto=ao_texto, pensar=pensar)
            except ServidorForaDoAr:
                self.caiu()
                if prioridade == AO_VIVO:
                    raise

    async def vigiar(self) -> None:
        self.caiu()     # a primeira conferência é a do início
        while True:
            await self._caiu.wait()
            self._caiu.clear()
            tentativa, dito = 0, ""
            while True:
                try:
                    await self._modelo.verificar()
                    break
                except ServidorForaDoAr:
                    motivo = "Sem conexão com o Ollama"
                except ErroDoModelo as e:
                    motivo = str(e)
                if motivo != dito:
                    log.warning("servidor de modelos indisponível")
                    self._ao_cair(motivo)
                    dito = motivo
                espera = self._esperas[min(tentativa, len(self._esperas) - 1)]
                tentativa += 1
                self._ja.clear()
                try:
                    async with asyncio.timeout(espera):
                        await self._ja.wait()
                    dito = ""       # a pessoa pediu: se falhar de novo, conta de novo
                except TimeoutError:
                    pass
            self._no_ar.set()
            if dito or tentativa:
                log.info("servidor de modelos de volta")
            await self._ao_voltar()
