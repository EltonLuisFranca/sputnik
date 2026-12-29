"""Conexões com o que é mais forte ou tem dados da pessoa: Claude Code e servidores MCP.

Configuração, toda opcional:

    [claude]
    ativo = true
    executavel = ""        # vazio: procura sozinho
    modelo = ""            # vazio: o padrão da conta
    limite_min = 30
    max_resposta = 6000

    [mcp.exemplo]
    url = "https://exemplo.com/mcp"
    descricao = "agenda e contatos"
    limite_s = 45
    pedidos_por_minuto = 100

    [whatsapp]
    script = "~/wa.py"     # o que ele precisa entender está em whatsapp.py

O token não fica aqui: `python -m cerebro.conexoes.token guardar exemplo`.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from cerebro.conexoes import claude_terminal
from cerebro.conexoes.acoes import Acoes, risco_da_acao
from cerebro.conexoes.claude_avisos import Avisos
from cerebro.conexoes.claude_code import ClaudeCode, validar_pasta
from cerebro.conexoes.cofre import NOME_VALIDO
from cerebro.conexoes.erros import ErroDoServidor
from cerebro.conexoes.mcp_cliente import ServidorMCP
from cerebro.conexoes.whatsapp import criar as criar_whatsapp
from cerebro.contratos import ErroDeFerramenta, Ferramenta, Risco

log = logging.getLogger(__name__)

__all__ = ["Conexoes", "criar_conexoes"]


class Conexoes:
    def __init__(self, config: dict[str, Any]) -> None:
        claude = config.get("claude") or {}
        self._claude = ClaudeCode(claude) if claude.get("ativo", True) else None
        self._telas = (config.get("ferramentas") or {}).get("telas") or {}
        self.avisos = Avisos()
        self._servidores: dict[str, ServidorMCP] = {}
        for nome, secao in (config.get("mcp") or {}).items():
            if not isinstance(secao, dict) or not secao.get("url") or not NOME_VALIDO.fullmatch(nome):
                log.warning("servidor MCP %r ignorado: falta a url ou o nome é inválido", nome)
                continue
            self._servidores[nome] = ServidorMCP(nome, secao)
        self._acoes = Acoes(self._servidores)
        try:
            self._whatsapp = criar_whatsapp(config)
        except OSError as erro:
            log.error("WhatsApp desligado: %s", erro)
            self._whatsapp = None
        self._abrindo: list[asyncio.Task] = []

    async def iniciar(self) -> None:
        """Não espera a rede: servidor fora do ar é tentado de novo quando alguém o usar."""
        self._abrindo = [asyncio.create_task(self._abrir(s)) for s in self._servidores.values()]

    async def _abrir(self, servidor: ServidorMCP) -> None:
        try:
            await servidor.atualizar()
            log.info("servidor MCP %s: %d ações", servidor.nome, len(servidor.acoes))
        except ErroDeFerramenta as erro:
            log.warning("servidor MCP %s: %s", servidor.nome, erro)
        except Exception:
            log.exception("servidor MCP %s", servidor.nome)

    async def encerrar(self) -> None:
        for tarefa in self._abrindo:
            tarefa.cancel()
        await asyncio.gather(*self._abrindo, return_exceptions=True)
        for servidor in self._servidores.values():
            await servidor.fechar()

    async def ler(self, servidor: str, acao: str, argumentos: dict[str, Any]) -> Any:
        """Consulta direta, para o que o próprio assistente monta. Só aceita ação de leitura."""
        s = self._servidores.get(servidor)
        if not s:
            raise ErroDeFerramenta(f"O servidor {servidor} não está na configuração.")
        await s.atualizar()
        if acao not in s.acoes or risco_da_acao(acao, s.acoes[acao]) is not Risco.LEITURA:
            raise ErroDeFerramenta(f"{servidor} não tem a consulta {acao}.")
        return await self._resposta(s, acao, argumentos, True)

    async def escrever(self, servidor: str, acao: str, argumentos: dict[str, Any]) -> Any:
        """Gravação que o próprio assistente monta. Quem chama já decidiu se precisava confirmar."""
        s = self._servidores.get(servidor)
        if not s:
            raise ErroDeFerramenta(f"O servidor {servidor} não está na configuração.")
        await s.atualizar()
        if acao not in s.acoes:
            raise ErroDeFerramenta(f"{servidor} não tem a ação {acao}.")
        return await self._resposta(s, acao, argumentos, False)

    @staticmethod
    async def _resposta(s: ServidorMCP, acao: str, argumentos: dict[str, Any], leitura: bool) -> Any:
        servidor, resposta = s.nome, await s.chamar(acao, argumentos, leitura)
        if resposta.get("isError"):
            raise ErroDoServidor(f"{servidor} respondeu com erro.")
        if isinstance(resposta.get("structuredContent"), dict):
            return resposta["structuredContent"]
        try:
            return json.loads("".join(b.get("text", "") for b in resposta.get("content", [])))
        except ValueError:
            raise ErroDeFerramenta(f"{servidor} respondeu num formato que não conheço.") from None

    def ferramentas(self) -> list[Ferramenta]:
        claude = [claude_terminal.ferramenta(self._claude.executavel, validar_pasta, self._telas, self.avisos), self._claude.ferramenta()] if self._claude else []
        whatsapp = self._whatsapp.ferramentas() if self._whatsapp else []
        return claude + self._acoes.ferramentas() + whatsapp


def criar_conexoes(config: dict[str, Any]) -> Conexoes:
    """`config` é a configuração inteira: daqui só se leem as seções `claude`, `mcp` e `whatsapp`."""
    return Conexoes(config)
