"""Peças de mentira para testar o núcleo."""

from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import Callable

from cerebro.contratos import Contexto, Ferramenta, Resultado, Risco
from cerebro.nucleo.filtro import Chamada
from cerebro.nucleo.modelo import AO_VIVO, Geracao


def chamar(nome: str, **args) -> Geracao:
    return Geracao(chamadas=[Chamada(nome, args)])


def dizer(texto: str) -> Geracao:
    return Geracao(texto=texto)


class ModeloFalso:
    """Devolve respostas combinadas. `roteiro` vale para a conversa; `roteiro_tarefa`, para as tarefas.
    Cada item é uma Geracao, uma exceção ou uma função que recebe as mensagens."""

    def __init__(self, roteiro=(), roteiro_tarefa=()):
        self.roteiro = list(roteiro)
        self.roteiro_tarefa = list(roteiro_tarefa)
        self.vistos: list[list[dict]] = []
        self.oferecidas: list[list[str]] = []

    async def gerar(self, mensagens, ferramentas=(), *, prioridade=AO_VIVO, ao_texto=None, pensar=False) -> Geracao:
        self.vistos.append(copy.deepcopy(mensagens))
        self.oferecidas.append([f.nome for f in ferramentas])
        await asyncio.sleep(0)
        fila = self.roteiro if prioridade == AO_VIVO else self.roteiro_tarefa
        item = fila.pop(0) if fila else dizer("Pronto.")
        if callable(item):
            item = item(mensagens)
            if asyncio.iscoroutine(item):
                item = await item
        if isinstance(item, Exception):
            raise item
        if item.texto and ao_texto:
            for pedaco in item.texto.split(" "):
                ao_texto(pedaco + " ")
                await asyncio.sleep(0)
        return item


class Registro:
    """Ferramentas de mentira que anotam o que rodou."""

    def __init__(self):
        self.rodou: list[tuple[str, dict]] = []

    def nomes(self) -> list[str]:
        return [n for n, _ in self.rodou]

    def fazer(self, nome: str, risco: Risco | Callable = Risco.LEITURA, *, resultado: Resultado | None = None,
              executar=None, **extra) -> Ferramenta:
        async def padrao(args: dict, ctx: Contexto) -> Resultado:
            self.rodou.append((nome, args))
            if executar:
                return await executar(args, ctx)
            return resultado or Resultado("feito")
        extra.setdefault("descrever", lambda a: (f"Usar {nome}", json.dumps(a, ensure_ascii=False)))
        return Ferramenta(nome, f"Ferramenta {nome}", {"type": "object", "properties": {}}, padrao, risco, **extra)


class Card:
    """Um card de mentira, ligado pelo socket de verdade."""

    def __init__(self, leitor, escritor):
        self.leitor, self.escritor = leitor, escritor
        self.recebidas: list[dict] = []
        self._novidade = asyncio.Event()
        self._tarefa = asyncio.create_task(self._ler())

    async def _ler(self):
        async for linha in self.leitor:
            self.recebidas.append(json.loads(linha))
            self._novidade.set()

    def mandar(self, **msg):
        self.escritor.write(json.dumps(msg).encode() + b"\n")

    async def esperar(self, condicao, limite: float = 5) -> dict:
        async with asyncio.timeout(limite):
            while True:
                for m in self.recebidas:
                    if condicao(m):
                        return m
                self._novidade.clear()
                await self._novidade.wait()

    async def tipo(self, t: str, limite: float = 5, **campos) -> dict:
        return await self.esperar(lambda m: m["t"] == t and all(m.get(k) == v for k, v in campos.items()), limite)

    def texto(self) -> str:
        return "".join(m["acrescenta"] for m in self.recebidas if m["t"] == "texto")

    def limpar(self):
        self.recebidas.clear()

    async def fechar(self):
        self._tarefa.cancel()
        self.escritor.close()


async def ate(condicao, limite: float = 5):
    async with asyncio.timeout(limite):
        while not condicao():
            await asyncio.sleep(0.005)
