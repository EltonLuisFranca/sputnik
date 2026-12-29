"""Bloco de anotações do assistente, na nota principal de um projeto num servidor MCP.

    [anotacoes]
    servidor = "exemplo"
    projeto = "Sputnik"            # procurado pelo nome
    projetos = "list-projects"
    lista = "list-notes"
    ler = "get-note"
    escrever = "update-note"
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, PedidoConfirmacao, Resultado, Risco
from cerebro.ferramentas.comum import objeto, opcao, texto, visivel
from cerebro.ferramentas.copiados import parece_segredo
from cerebro.ferramentas.programas import simples

CABEM = 5000            # caracteres devolvidos ao modelo
_SENHA = re.compile(r"\b(?:senha|password|pin|token|codigo de seguranca|cvv)\b")
_VAZIAS = {"o", "a", "os", "as", "de", "do", "da", "que", "e", "um", "uma", "meu", "minha", "sobre", "qual", "quem"}


def _palavras(t: str) -> set[str]:
    return set(re.findall(r"\w+", simples(t))) - _VAZIAS


class Anotacoes:
    """`ler` e `escrever` recebem (servidor, ação, argumentos)."""

    def __init__(self, secao: dict[str, Any], ler: Callable[[str, str, dict[str, Any]], Awaitable[Any]],
                 escrever: Callable[[str, str, dict[str, Any]], Awaitable[Any]]) -> None:
        self._c, self._ler, self._escrever = secao, ler, escrever
        self._projeto: int | None = None
        self._um_por_vez = asyncio.Lock()       # apagar lê, muda e grava

    async def _achar_projeto(self) -> int:
        if self._projeto is None:
            nome = str(self._c.get("projeto") or "Sputnik")
            projetos = (await self._ler(self._c["servidor"], self._c["projetos"], {})).get("projects", [])
            self._projeto = next((p["id"] for p in projetos if simples(str(p.get("name"))) == simples(nome)), None)
            if self._projeto is None:
                raise ErroDeFerramenta(f"O bloco de anotações ainda não existe: falta criar um projeto chamado \"{nome}\" "
                                       f"em {self._c['servidor']}. Nada foi anotado.")
        return self._projeto

    async def _conteudo(self, projeto: int) -> tuple[int | None, str]:
        notas = (await self._ler(self._c["servidor"], self._c["lista"], {"project_id": projeto})).get("notes", [])
        principal = next((n["id"] for n in notas if n.get("is_main")), None)
        if principal is None:
            return None, ""
        nota = await self._ler(self._c["servidor"], self._c["ler"], {"project_id": projeto, "note_id": principal})
        return principal, str((nota.get("note") or {}).get("content") or "")

    async def _usar(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        acao = opcao(args, "acao", ("anotar", "consultar", "apagar"))
        dito = " ".join(texto(args, "texto", 1000, padrao="").split())
        if acao != "consultar" and not dito:
            raise ErroDeFerramenta("Falta dizer o quê.")
        if acao == "anotar" and (_SENHA.search(simples(dito)) or any(map(parece_segredo, dito.split()))):
            raise ErroDeFerramenta("Senhas e códigos não vão para as anotações. Nada foi anotado.")
        async with self._um_por_vez:
            projeto = await self._achar_projeto()
            if acao == "anotar":
                await self._escrever(self._c["servidor"], self._c["escrever"], {
                    "project_id": projeto, "mode": "append", "content": f"- {date.today():%d/%m/%Y}: {dito}"})
                return Resultado(f"Anotado: {dito}")
            principal, conteudo = await self._conteudo(projeto)
            linhas = [li for li in conteudo.splitlines() if li.strip()]
            querem = _palavras(dito)
            if acao == "apagar":
                return await self._apagar(projeto, principal, conteudo, querem, ctx)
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

    async def _apagar(self, projeto: int, principal: int | None, conteudo: str, querem: set[str],
                      ctx: Contexto) -> Resultado:
        linhas = conteudo.splitlines()
        notas = [(len(querem & _palavras(li)), i) for i, li in enumerate(linhas) if li.strip()]
        melhor, qual = max(notas, key=lambda n: n[0], default=(0, -1))
        if not melhor or principal is None:
            raise ErroDeFerramenta("Não achei essa anotação.")
        if sum(n == melhor for n, _ in notas) > 1:
            raise ErroDeFerramenta("Mais de uma anotação combina. Consulte e pergunte qual é.")
        linha = visivel(linhas[qual].strip())
        if not await ctx.confirmar(PedidoConfirmacao(Risco.SEMPRE, "Apagar anotação", linha)):
            raise ErroDeFerramenta("A pessoa não autorizou. Nada foi apagado.")
        await self._escrever(self._c["servidor"], self._c["escrever"], {
            "project_id": projeto, "note_id": principal, "mode": "replace",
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
