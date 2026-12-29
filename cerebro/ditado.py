"""Ditado: cada frase falada é escrita onde está o cursor, até a pessoa mandar parar."""

from __future__ import annotations

import asyncio
import re

from cerebro.ferramentas import teclado
from cerebro.ferramentas.programas import simples

_FALAR = r"(?:falar|falo|falando|disser|digo|ditar|dito|ditando|dizer|dizendo)"
_COMECAR = re.compile(
    rf"\b(?:escrev|digit|anot|transcrev)\w*\b.{{0,40}}\b(?:o que|tudo|oque|conforme|enquanto|que)\b.{{0,12}}\beu\b.{{0,14}}\b{_FALAR}\b"
    r"|\bmodo (?:de )?ditado\b|\b(?:comec|inici|ativ|lig|abr)\w* (?:o |um |a )?ditado\b|\b(?:quero|vou) ditar\b")
_PARAR = re.compile(
    r"^(?P<antes>.*?)(?:\b(?:sputnik )?(?:pode |ja pode )?(?:para|parar|pare|encerra|encerrar|termina|terminar|desliga|fim)"
    r" (?:de |do |o |com o )*(?:escrever|ditar|ditado|digitar|escrita)|^(?:pronto |ok |ta bom |ja )*pode parar"
    r"|^sputnik (?:para|pare|chega|pronto))$")
_APAGAR = re.compile(r"^(?:nao )?(?:apaga|apague|apagar|desfaz|desfaca|corrige)(?: (?:isso|essa|a|ultima|frase|parte|o|que|escreveu))*$")
_SINAIS = [
    (r"[,.]?\s*\bnovo par[áa]grafo\b[,.]?\s*", "\n\n"), (r"[,.]?\s*\b(?:nova linha|pula(?:r)? (?:uma )?linha)\b[,.]?\s*", "\n"),
    (r"[,.]?\s*\bponto final\b[,.]?", "."), (r"[,.]?\s*\bponto de interroga[çc][ãa]o\b[,.?]?", "?"),
    (r"[,.]?\s*\bponto de exclama[çc][ãa]o\b[,.!]?", "!"), (r"[,.]?\s*\bdois pontos\b[,.:]?", ":"),
    (r"[,.]?\s*\bv[íi]rgula\b[,.]?", ","),
]


def _limpo(t: str) -> str:
    return " ".join(re.findall(r"\w+", simples(t)))


def quer_ditar(pedido: str) -> bool:
    return len(pedido) < 140 and bool(_COMECAR.search(_limpo(pedido)))


def pontuar(t: str) -> str:
    for falado, sinal in _SINAIS:
        t = re.sub(falado, sinal, t, flags=re.I)
    return t


class Ditado:
    def __init__(self) -> None:
        self.ligado = False
        self._guardado: tuple[str, bytes] | None = None
        self._emenda = ""
        self._fila = asyncio.Lock()     # as frases saem na ordem em que foram ditas

    async def comecar(self) -> None:
        self.ligado, self._emenda = True, ""
        self._guardado = await teclado.guardar()

    async def parar(self) -> None:
        self.ligado = False
        async with self._fila:
            await teclado.devolver(self._guardado)
            self._guardado = None

    async def frase(self, dito: str) -> bool:
        """Escreve. Falso quando a pessoa mandou parar."""
        async with self._fila:
            limpo = _limpo(dito)
            if fim := _PARAR.match(limpo):
                # "…até amanhã. Para de escrever": o que veio antes ainda é texto.
                palavras = len(fim["antes"].split())
                inicio = [m.end() for m in re.finditer(r"\w+", dito)][:palavras]
                if palavras and len(inicio) == palavras:
                    await self._escrever(dito[:inicio[-1]] + ".")
                return False
            if _APAGAR.match(limpo):
                await teclado.desfazer()
            else:
                await self._escrever(dito)
            return True

    async def _escrever(self, dito: str) -> None:
        t = pontuar(dito.strip())
        if not t.strip():
            return
        cola = t[0] in ",.?!:\n"
        await teclado.colar(("" if cola else self._emenda) + t)
        self._emenda = "" if t.endswith("\n") else " "
