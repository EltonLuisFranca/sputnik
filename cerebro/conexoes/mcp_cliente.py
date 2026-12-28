"""Cliente MCP mínimo por Streamable HTTP: listar e chamar ferramentas.

Fala as duas gerações do protocolo: a atual (2026-07-28), sem sessão, e a anterior, com `initialize`
e `Mcp-Session-Id`. A geração é descoberta com `server/discover`, como a especificação sugere.
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from collections import deque
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from cerebro.conexoes import cofre
from cerebro.contratos import ErroDeFerramenta

ATUAL = "2026-07-28"
ANTIGA = "2025-11-25"
CLIENTE = {"name": "sputnik", "version": "0.1.0"}
MAX_BYTES = 4 * 1024 * 1024
VALIDADE_S = 600  # de quanto em quanto tempo a lista de ações é relida
ERROS_MODERNOS = (-32020, -32021, -32022)


class SemResposta(ErroDeFerramenta):
    """A rede falhou depois do envio: não se sabe se o servidor executou."""


class SessaoExpirada(Exception):
    """O servidor recusou a sessão antes de executar qualquer coisa."""


class ErroRpc(ErroDeFerramenta):
    def __init__(self, codigo: Any, mensagem: str, dados: Any = None) -> None:
        super().__init__(f"O servidor recusou o pedido: {mensagem[:500]}")
        self.codigo, self.dados = codigo, dados


@dataclass(frozen=True)
class Conexao:
    """O que foi combinado com o servidor. Imutável: um pedido em voo não muda se outro reconectar."""

    versao: str = ATUAL
    sessao: str = ""


class ServidorMCP:
    def __init__(self, nome: str, config: dict[str, Any]) -> None:
        self.nome = nome
        self.descricao = str(config.get("descricao") or nome)
        self.acoes: dict[str, dict[str, Any]] = {}
        self.instrucoes = ""
        self._url = str(config.get("url") or "")
        self._limite_s = float(config.get("limite_s", 45))
        self._por_minuto = int(config.get("pedidos_por_minuto", 100))
        self._envios: deque[float] = deque()
        self._http: httpx.AsyncClient | None = None
        self._token = ""
        self._conexao: Conexao | None = None
        self._lista_ate = 0.0
        self._trava_lista = asyncio.Lock()
        self._trava_conexao = asyncio.Lock()
        self._id = 0

    # --- uso --------------------------------------------------------------------------------

    async def atualizar(self, forcar: bool = False) -> None:
        """Conecta, se preciso, e relê a lista de ações quando ela vence."""
        async with self._trava_lista:
            if not forcar and self.acoes and time.monotonic() < self._lista_ate:
                return
            try:
                await self._repetindo_sessao(self._listar)
            except ErroDeFerramenta:
                if forcar or not self.acoes:
                    raise
                # Lista antiga serve: se o servidor continuar fora, a própria chamada avisa.

    async def chamar(self, acao: str, argumentos: dict[str, Any], leitura: bool) -> dict[str, Any]:
        """Executa a ação. Só leitura é repetida depois de falha de rede."""
        parametros = {"name": acao, "arguments": argumentos}
        extras = _cabecalhos_de_parametros(self.acoes[acao].get("inputSchema") or {}, argumentos)

        async def pedir(conexao: Conexao) -> dict[str, Any]:
            return await self._pedir(conexao, "tools/call", parametros, extras)

        try:
            resultado = await self._repetindo_sessao(pedir)
        except SemResposta:
            if not leitura:
                raise SemResposta(
                    f"A conexão com {self.nome} caiu durante {acao}. Não sei se foi executado. "
                    "Confira com uma consulta antes de tentar de novo."
                ) from None
            await asyncio.sleep(0.5)
            resultado = await self._repetindo_sessao(pedir)
        if resultado.get("resultType", "complete") != "complete":
            raise ErroDeFerramenta(f"{acao} precisa de uma etapa que o Sputnik ainda não faz.")
        return resultado

    async def fechar(self) -> None:
        if self._http:
            await self._http.aclose()
            self._http = None

    # --- protocolo --------------------------------------------------------------------------

    async def _repetindo_sessao(self, acao):
        """Sessão recusada quer dizer que nada foi executado: reabrir e repetir é seguro."""
        for _ in range(2):
            async with self._trava_conexao:
                conexao = self._conexao = self._conexao or await self._conectar()
            try:
                return await acao(conexao)
            except SessaoExpirada:
                if self._conexao is conexao:  # outra chamada pode já ter reaberto
                    self._conexao = None
        raise ErroDeFerramenta(f"O servidor {self.nome} não mantém a sessão aberta.")

    async def _conectar(self) -> Conexao:
        endereco = urlsplit(self._url)
        local = endereco.hostname in ("127.0.0.1", "localhost", "::1")
        if endereco.scheme != "https" and not (endereco.scheme == "http" and local):
            raise ErroDeFerramenta(f"O endereço de {self.nome} precisa começar com https://.")
        if self._http is None:
            # Sem seguir redirecionamento: o token não pode ir parar em outro endereço.
            self._http = httpx.AsyncClient(follow_redirects=False)
        self._token = await cofre.ler(self.nome)
        conexao = Conexao()
        try:
            info = await self._pedir(conexao, "server/discover", {})
            if ATUAL not in info.get("supportedVersions", [ATUAL]):
                conexao, info = await self._iniciar_antiga()
        except ErroRpc as erro:
            if erro.codigo in ERROS_MODERNOS and not _aceita_antiga(erro):
                raise
            conexao, info = await self._iniciar_antiga()
        self.instrucoes = str(info.get("instructions") or "")
        return conexao

    async def _iniciar_antiga(self) -> tuple[Conexao, dict[str, Any]]:
        info = await self._pedir(Conexao(versao=""), "initialize", {
            "protocolVersion": ANTIGA, "capabilities": {}, "clientInfo": CLIENTE,
        })
        conexao = Conexao(str(info.get("protocolVersion") or ANTIGA), info.pop("_sessao", ""))
        await self._pedir(conexao, "notifications/initialized", None)
        return conexao, info

    async def _listar(self, conexao: Conexao) -> None:
        acoes: dict[str, dict[str, Any]] = {}
        parametros: dict[str, Any] = {}
        for _ in range(50):
            pagina = await self._pedir(conexao, "tools/list", parametros)
            for acao in pagina.get("tools") or []:
                if isinstance(acao, dict) and isinstance(acao.get("name"), str):
                    acoes[acao["name"]] = acao
            if (cursor := pagina.get("nextCursor")) is None:
                break
            parametros = {"cursor": cursor}
        self.acoes = acoes
        self._lista_ate = time.monotonic() + VALIDADE_S

    async def _pedir(
        self, conexao: Conexao, metodo: str, parametros: dict[str, Any] | None,
        extras: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Um POST. `parametros` None manda uma notificação, que não tem resposta."""
        await self._respeitar_limite()
        corpo: dict[str, Any] = {"jsonrpc": "2.0", "method": metodo}
        cabecalhos = {"Accept": "application/json, text/event-stream"}
        if conexao.versao:
            cabecalhos["MCP-Protocol-Version"] = conexao.versao
        if self._token:
            cabecalhos["Authorization"] = f"Bearer {self._token}"
        if conexao.sessao:
            cabecalhos["Mcp-Session-Id"] = conexao.sessao
        if parametros is not None:
            self._id += 1
            corpo |= {"id": self._id, "params": dict(parametros)}
        if conexao.versao == ATUAL:
            corpo["params"]["_meta"] = {
                "io.modelcontextprotocol/protocolVersion": ATUAL,
                "io.modelcontextprotocol/clientInfo": CLIENTE,
                "io.modelcontextprotocol/clientCapabilities": {},
            }
            cabecalhos["Mcp-Method"] = metodo
            if metodo == "tools/call":
                cabecalhos["Mcp-Name"] = _valor_de_cabecalho(parametros["name"])
            cabecalhos |= extras or {}

        try:
            async with asyncio.timeout(self._limite_s):
                async with self._http.stream(
                    "POST", self._url, json=corpo, headers=cabecalhos,
                    timeout=httpx.Timeout(self._limite_s, connect=10),
                ) as resposta:
                    return await self._ler(resposta, corpo.get("id"), metodo, conexao)
        except (httpx.ConnectError, httpx.ConnectTimeout):
            raise ErroDeFerramenta(
                f"O servidor {self.nome} está fora do ar ou sem internet. Nada foi executado."
            ) from None
        except (httpx.HTTPError, TimeoutError):
            raise SemResposta(f"O servidor {self.nome} não respondeu a tempo.") from None

    async def _ler(
        self, resposta: httpx.Response, id_: int | None, metodo: str, conexao: Conexao
    ) -> dict[str, Any]:
        codigo = resposta.status_code
        if codigo in (401, 403):
            raise ErroDeFerramenta(
                f"O servidor {self.nome} não aceitou a chave de acesso. A pessoa precisa rodar: "
                f"python -m cerebro.conexoes.token guardar {self.nome}"
            )
        if codigo == 429:
            espera = resposta.headers.get("retry-after", "")
            raise ErroDeFerramenta(
                f"O servidor {self.nome} recebeu pedidos demais. Espere "
                + (f"{espera} segundos." if espera.isdigit() else "um minuto.")
            )
        if codigo >= 500 and metodo != "server/discover":
            raise SemResposta(f"O servidor {self.nome} falhou (erro {codigo}).")
        if id_ is None:
            return {}
        mensagem = await _mensagem(resposta, id_)
        if codigo == 404 and conexao.sessao:
            raise SessaoExpirada
        if mensagem is None:
            if codigo >= 300:
                # Servidor antigo recusando o primeiro pedido novo cai aqui também.
                raise ErroRpc(None, f"resposta HTTP {codigo}")
            raise SemResposta(f"O servidor {self.nome} fechou a resposta no meio.")
        if "error" in mensagem:
            erro = mensagem["error"] if isinstance(mensagem["error"], dict) else {}
            raise ErroRpc(erro.get("code"), str(erro.get("message", "sem detalhe")), erro.get("data"))
        resultado = mensagem.get("result")
        resultado = resultado if isinstance(resultado, dict) else {}
        if metodo == "initialize":
            resultado["_sessao"] = resposta.headers.get("mcp-session-id", "")
        return resultado

    async def _respeitar_limite(self) -> None:
        while True:
            agora = time.monotonic()
            while self._envios and agora - self._envios[0] > 60:
                self._envios.popleft()
            if len(self._envios) < self._por_minuto:
                self._envios.append(agora)
                return
            await asyncio.sleep(60 - (agora - self._envios[0]) + 0.05)


async def _mensagem(resposta: httpx.Response, id_: int) -> dict[str, Any] | None:
    """A resposta ao pedido `id_`, vinda como JSON ou como fluxo de eventos."""
    fluxo = "text/event-stream" in resposta.headers.get("content-type", "")
    bruto, visto = bytearray(), 0
    async for pedaco in resposta.aiter_bytes():
        bruto += pedaco
        if len(bruto) > MAX_BYTES:
            raise ErroDeFerramenta("A resposta do servidor é grande demais. Filtre mais o pedido.")
        if not fluxo:
            continue
        while fim := re.compile(rb"\r?\n\r?\n").search(bruto, visto):
            achada = _json_rpc(_dados_do_evento(bytes(bruto[: fim.start()])), id_)
            if achada is not None:
                return achada
            del bruto[: fim.end()]
            visto = 0
        visto = max(0, len(bruto) - 3)
    return _json_rpc(_dados_do_evento(bytes(bruto)) if fluxo else bytes(bruto), id_)


def _dados_do_evento(evento: bytes) -> bytes:
    linhas = re.split(rb"\r?\n", evento)
    return b"\n".join(li[5:].removeprefix(b" ") for li in linhas if li.startswith(b"data:"))


def _json_rpc(bruto: bytes, id_: int) -> dict[str, Any] | None:
    try:
        msg = json.loads(bruto)
    except ValueError:
        return None
    if not isinstance(msg, dict) or not ("result" in msg or "error" in msg):
        return None
    # Erro pode vir sem id, quando o servidor nem chegou a ler o pedido.
    return msg if msg.get("id") == id_ or ("error" in msg and msg.get("id") is None) else None


def _aceita_antiga(erro: ErroRpc) -> bool:
    versoes = erro.dados.get("supported") if isinstance(erro.dados, dict) else None
    return isinstance(versoes, list) and any(isinstance(v, str) and v < ATUAL for v in versoes)


def _valor_de_cabecalho(valor: Any) -> str:
    texto = ("true" if valor else "false") if isinstance(valor, bool) else str(valor)
    simples = re.fullmatch(r"[\x21-\x7e]([\x20-\x7e\t]*[\x21-\x7e])?", texto)
    if simples and not (texto.startswith("=?base64?") and texto.endswith("?=")):
        return texto
    return f"=?base64?{base64.b64encode(texto.encode()).decode()}?="


def _cabecalhos_de_parametros(esquema: dict[str, Any], valores: Any) -> dict[str, str]:
    """Parâmetros que o servidor pede também no cabeçalho (`x-mcp-header`)."""
    saida: dict[str, str] = {}
    if not isinstance(valores, dict):
        return saida
    for nome, sub in (esquema.get("properties") or {}).items():
        if not isinstance(sub, dict) or valores.get(nome) is None:
            continue
        cabecalho = sub.get("x-mcp-header")
        if isinstance(cabecalho, str) and re.fullmatch(r"[\w!#$%&'*+.^`|~-]+", cabecalho, re.ASCII):
            saida[f"Mcp-Param-{cabecalho}"] = _valor_de_cabecalho(valores[nome])
        saida |= _cabecalhos_de_parametros(sub, valores[nome])
    return saida
