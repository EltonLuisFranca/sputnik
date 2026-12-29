"""Bloco de anotações do assistente: uma nota só dele, num servidor MCP.

    [anotacoes]
    servidor = "exemplo"
    nota = "Sputnik"               # título; criada na primeira anotação
    lista = "list-notes"
    ler = "get-note"
    criar = "create-note"
    escrever = "update-note"
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import date
from pathlib import Path
from typing import Any

from cerebro.conexoes.erros import ErroDoServidor
from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, PedidoConfirmacao, Resultado, Risco
from cerebro.ferramentas.comum import objeto, opcao, texto, visivel
from cerebro.ferramentas.copiados import parece_segredo
from cerebro.ferramentas.programas import simples
from cerebro.nucleo.tarefas import gravar_privado

log = logging.getLogger("sputnik.anotacoes")
CABEM = 5000            # caracteres devolvidos ao modelo
_SENHA = re.compile(r"\b(?:senha|password|pin|token|codigo de seguranca|cvv)\b")
_VAZIAS = {"o", "a", "os", "as", "de", "do", "da", "que", "e", "um", "uma", "meu", "minha", "sobre", "qual", "quem"}


def _palavras(t: str) -> set[str]:
    return set(re.findall(r"\w+", simples(t))) - _VAZIAS


class Anotacoes:
    """`ler` e `escrever` recebem (servidor, ação, argumentos). O número da nota fica em `arquivo`."""

    def __init__(self, secao: dict[str, Any], ler: Callable[[str, str, dict[str, Any]], Awaitable[Any]],
                 escrever: Callable[[str, str, dict[str, Any]], Awaitable[Any]], arquivo: Path) -> None:
        self._c, self._ler, self._escrever, self._arquivo = secao, ler, escrever, arquivo
        self._titulo = str(secao.get("nota") or "Sputnik")
        self._um_por_vez = asyncio.Lock()       # apagar lê, muda e grava
        try:
            self._nota: int | None = int(json.loads(arquivo.read_text("utf-8"))["nota"])
        except (OSError, ValueError, TypeError, KeyError):
            self._nota = None

    def _lembrar(self, nota: int | None) -> int | None:
        if nota != self._nota:
            self._nota = nota
            try:
                gravar_privado(self._arquivo, json.dumps({"nota": nota}))
            except OSError as e:
                log.error("não deu para guardar o número da nota: %s", type(e).__name__)
        return nota

    async def _achar(self) -> int | None:
        if self._nota is None:
            achadas = (await self._ler(self._c["servidor"], self._c["lista"], {"search": self._titulo, "limit": 30})).get("notes", [])
            self._lembrar(next((n["id"] for n in achadas if n.get("is_mine") and not n.get("kind")
                                and simples(str(n.get("title"))) == simples(self._titulo)), None))
        return self._nota

    async def _na_nota(self, fazer: Callable[[int | None], Awaitable[Any]]) -> Any:
        """Se a nota guardada foi apagada na tela, procura outra vez antes de desistir."""
        guardada = self._nota is not None
        try:
            return await fazer(await self._achar())
        except ErroDoServidor:
            if not guardada:
                raise
            self._lembrar(None)
            return await fazer(await self._achar())

    async def _anotar(self, linha: str) -> None:
        async def gravar(nota: int | None) -> None:
            if nota is None:
                criada = await self._escrever(self._c["servidor"], self._c["criar"], {"title": self._titulo, "content": linha})
                self._lembrar(criada["note"]["id"])
            else:
                await self._escrever(self._c["servidor"], self._c["escrever"], {
                    "note_id": nota, "mode": "append", "content": linha})
        await self._na_nota(gravar)

    async def _conteudo(self) -> str:
        async def ler(nota: int | None) -> str:
            if nota is None:
                return ""
            return str((await self._ler(self._c["servidor"], self._c["ler"], {"note_id": nota}))["note"].get("content") or "")
        return await self._na_nota(ler)

    async def _usar(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        acao = opcao(args, "acao", ("anotar", "consultar", "apagar"))
        dito = " ".join(texto(args, "texto", 1000, padrao="").split())
        if acao != "consultar" and not dito:
            raise ErroDeFerramenta("Falta dizer o quê.")
        if acao == "anotar" and (_SENHA.search(simples(dito)) or any(map(parece_segredo, dito.split()))):
            raise ErroDeFerramenta("Senhas e códigos não vão para as anotações. Nada foi anotado.")
        async with self._um_por_vez:
            if acao == "anotar":
                await self._anotar(f"- {date.today():%d/%m/%Y}: {dito}")
                return Resultado(f"Anotado: {dito}")
            conteudo = await self._conteudo()
            linhas = [li for li in conteudo.splitlines() if li.strip()]
            querem = _palavras(dito)
            if acao == "apagar":
                return await self._apagar(conteudo, querem, ctx)
        if len(conteudo) > CABEM:       # não cabe tudo: primeiro o que combina, depois o mais novo
            ordem = sorted(range(len(linhas)), key=lambda i: (-len(querem & _palavras(linhas[i])), -i))
            escolhidas, usado = [], 0
            for i in ordem:
                usado += len(linhas[i]) + 1
                if usado > CABEM:
                    break
                escolhidas.append(i)
            linhas = [linhas[i] for i in sorted(escolhidas)]
        return Resultado("Anotações:\n" + "\n".join(linhas) if linhas else "Não há nada anotado ainda.", externo=True)

    async def _apagar(self, conteudo: str, querem: set[str], ctx: Contexto) -> Resultado:
        linhas = conteudo.splitlines()
        notas = [(len(querem & _palavras(li)), i) for i, li in enumerate(linhas) if li.strip()]
        melhor, qual = max(notas, key=lambda n: n[0], default=(0, -1))
        if not melhor or self._nota is None:
            raise ErroDeFerramenta("Não achei essa anotação.")
        if sum(n == melhor for n, _ in notas) > 1:
            raise ErroDeFerramenta("Mais de uma anotação combina. Consulte e pergunte qual é.")
        linha = visivel(linhas[qual].strip())
        if not await ctx.confirmar(PedidoConfirmacao(Risco.SEMPRE, "Apagar anotação", linha)):
            raise ErroDeFerramenta("A pessoa não autorizou. Nada foi apagado.")
        await self._escrever(self._c["servidor"], self._c["escrever"], {
            "note_id": self._nota, "mode": "replace",
            "content": "\n".join(linhas[:qual] + linhas[qual + 1:])})
        return Resultado(f"Apagada: {linha}", externo=True)

    def ferramentas(self) -> list[Ferramenta]:
        return [Ferramenta(
            nome="anotacoes",
            descricao="Bloco de anotações permanente da pessoa. anotar: só quando ela pedir para anotar ou lembrar de algo. "
                      "consultar: o que ela já pediu para guardar. Nunca anote senha nem conversa de WhatsApp.",
            parametros=objeto({
                "acao": {"type": "string", "enum": ["anotar", "consultar", "apagar"]},
                "texto": {"type": "string", "description": "anotar: a frase completa, que se entenda sozinha depois. "
                                                           "consultar e apagar: palavras do assunto"},
            }, ["acao"]),
            executar=self._usar, risco=Risco.REVERSIVEL, grupo="anotacoes", limite_s=150, privada=True,
            descrever=lambda a: ("Anotações", f"{a.get('acao')}: {visivel(str(a.get('texto') or ''))}"))]
