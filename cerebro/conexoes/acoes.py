"""As duas ferramentas que dão ao modelo acesso aos servidores MCP: achar uma ação e usá-la.

Um servidor pode ter dezenas de ações. Oferecer todas esgotaria o contexto de um modelo pequeno, então
ele busca por palavras, recebe poucas com o resumo dos argumentos e chama pelo nome.
"""

from __future__ import annotations

import json
import re
from typing import Any

from cerebro.conexoes.busca import APAGAR, buscar, palavras
from cerebro.conexoes.esquema import conferir, encurtar, resumir
from cerebro.conexoes.mcp_cliente import ErroRpc, ServidorMCP
from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco

QUANTAS = 4
AVISO = {
    Risco.LEITURA: "só consulta",
    Risco.MUDA: "altera dados, a pessoa confirma",
    Risco.SEMPRE: "apaga ou desfaz, a pessoa confirma",
}


def risco_da_acao(nome: str, acao: dict[str, Any]) -> Risco:
    anotacoes = acao.get("annotations") or {}
    if set(palavras(nome)) & APAGAR:  # o nome vale mais que um "só leitura" anunciado por engano
        return Risco.SEMPRE
    if anotacoes.get("readOnlyHint") is True:
        return Risco.LEITURA
    if anotacoes.get("destructiveHint") is True:
        return Risco.SEMPRE
    return Risco.MUDA


class Acoes:
    def __init__(self, servidores: dict[str, ServidorMCP], max_resposta: int = 5000) -> None:
        self._servidores = servidores
        self._max_resposta = max_resposta

    def ferramentas(self) -> list[Ferramenta]:
        if not self._servidores:
            return []
        lista = "; ".join(f"{n}: {s.descricao}" for n, s in self._servidores.items())
        servidor = {"type": "string", "enum": list(self._servidores), "description": lista}
        exigir = ["servidor"] if len(self._servidores) > 1 else []
        return [
            Ferramenta(
                nome="buscar_acao",
                descricao=(
                    f"Acha o que dá para fazer nos serviços da pessoa ({lista}). Use sempre antes de "
                    "usar_acao, para saber o nome e os argumentos."
                ),
                parametros={
                    "type": "object",
                    "properties": {
                        "servidor": servidor,
                        "o_que": {
                            "type": "string",
                            "description": "Verbo e assunto, como 'listar contas' ou 'criar tarefa'.",
                        },
                    },
                    "required": [*exigir, "o_que"],
                },
                executar=self._buscar,
                risco=Risco.LEITURA,
                grupo="mcp",
                limite_s=100,
            ),
            Ferramenta(
                nome="usar_acao",
                descricao=(
                    "Executa uma ação encontrada com buscar_acao. Nunca invente nomes nem códigos (id): "
                    "consulte antes."
                ),
                parametros={
                    "type": "object",
                    "properties": {
                        "servidor": servidor,
                        "acao": {"type": "string", "description": "Nome exato que buscar_acao mostrou."},
                        "argumentos": {
                            "type": "object",
                            "description": "Argumentos da ação, como buscar_acao mostrou.",
                        },
                    },
                    "required": [*exigir, "acao"],
                    "additionalProperties": True,  # veja a tolerância em _preparar
                },
                executar=self._usar,
                risco=self._risco,
                descrever=self._descrever,
                grupo="mcp",
                limite_s=100,
                recurso=self._recurso,
            ),
        ]

    # --- buscar -----------------------------------------------------------------------------

    async def _buscar(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        servidor = self._servidor(args)
        consulta = str(args.get("o_que") or "").strip()
        await servidor.atualizar()
        achadas = buscar(servidor.acoes, consulta)
        if not achadas:
            assuntos = sorted({p for nome in servidor.acoes for p in palavras(nome)})
            return Resultado(
                f"Nenhuma ação combina com '{encurtar(consulta, 80)}'. Tente com estas palavras: "
                + encurtar(", ".join(assuntos), 700),
                ok=False,
                externo=True,
            )
        partes = []
        for nome in achadas[:QUANTAS]:
            acao = servidor.acoes[nome]
            descricao = encurtar(str(acao.get("description") or acao.get("title") or ""), 240)
            partes.append(
                f"{nome} [{AVISO[risco_da_acao(nome, acao)]}]: {descricao}\n"
                + resumir(acao.get("inputSchema") or {})
            )
        if dicas := self._dicas(servidor.instrucoes, achadas[:QUANTAS]):
            partes.append(f"Orientações do serviço: {dicas}")
        if resto := achadas[QUANTAS : QUANTAS + 6]:
            partes.append(f"Outras parecidas: {', '.join(resto)}")
        return Resultado("\n\n".join(partes), externo=True)

    @staticmethod
    def _dicas(instrucoes: str, nomes: list[str]) -> str:
        """Só as frases das instruções que citam as ações achadas: o texto inteiro não cabe."""
        frases = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ú\d`-])|\n\s*\n", instrucoes)
        return encurtar(" ".join(f for f in frases if any(n in f for n in nomes)), 500)

    # --- usar -------------------------------------------------------------------------------

    def _servidor(self, args: dict[str, Any]) -> ServidorMCP:
        nome = str(args.get("servidor") or "").strip()
        if not nome and len(self._servidores) == 1:
            return next(iter(self._servidores.values()))
        if nome not in self._servidores:
            raise ErroDeFerramenta(f"Servidor desconhecido. Use um destes: {', '.join(self._servidores)}.")
        return self._servidores[nome]

    def _preparar(self, args: dict[str, Any]) -> tuple[ServidorMCP, str, dict[str, Any]]:
        """Servidor, nome real da ação e argumentos conferidos: o que o card mostra é o que roda."""
        servidor = self._servidor(args)
        pedida = str(args.get("acao") or "").strip()
        nome = _achar_nome(pedida, servidor.acoes)
        if nome is None:
            parecidas = buscar(servidor.acoes, pedida)[:3]
            raise ErroDeFerramenta(
                f"Não existe a ação '{encurtar(pedida, 60)}'. "
                + (f"Parecidas: {', '.join(parecidas)}. " if parecidas else "")
                + "Use buscar_acao para ver o nome certo.",
                externo=True,
            )
        if "argumentos" in args:
            argumentos = args["argumentos"]
        else:  # modelo pequeno às vezes põe os argumentos soltos, fora do objeto
            argumentos = {k: v for k, v in args.items() if k not in ("servidor", "acao")}
        if not isinstance(argumentos, dict):
            raise ErroDeFerramenta("'argumentos' deve ser um objeto JSON.")
        esquema = servidor.acoes[nome].get("inputSchema") or {}
        if problemas := conferir(argumentos, esquema):
            raise ErroDeFerramenta(
                f"Argumentos errados para {nome}: {'; '.join(problemas[:6])}. Corrija e chame de novo.\n"
                + resumir(esquema),
                externo=True,
            )
        return servidor, nome, argumentos

    def _risco(self, args: dict[str, Any]) -> Risco:
        try:
            servidor = self._servidor(args)
            nome = _achar_nome(str(args.get("acao") or "").strip(), servidor.acoes)
        except ErroDeFerramenta:
            return Risco.MUDA
        # Ação desconhecida não chega a rodar: _preparar recusa.
        return risco_da_acao(nome, servidor.acoes[nome]) if nome else Risco.MUDA

    def _descrever(self, args: dict[str, Any]) -> tuple[str, str]:
        servidor, nome, argumentos = self._preparar(args)
        acao = servidor.acoes[nome]
        titulo = acao.get("title") or (acao.get("annotations") or {}).get("title") or nome
        detalhe = (
            f"Servidor: {servidor.nome}\nAção: {nome}\nArgumentos:\n"
            + json.dumps(argumentos, ensure_ascii=False, indent=2)
        )
        return f"{servidor.nome}: {encurtar(str(titulo), 80)}", detalhe

    def _recurso(self, args: dict[str, Any]) -> str | None:
        """O que altera o mesmo servidor roda em ordem."""
        if self._risco(args) is Risco.LEITURA:
            return None
        try:
            return f"mcp:{self._servidor(args).nome}"
        except ErroDeFerramenta:
            return None

    async def _usar(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        servidor, nome, argumentos = self._preparar(args)
        ctx.informar(f"Consultando {servidor.nome}", None)
        leitura = risco_da_acao(nome, servidor.acoes[nome]) is Risco.LEITURA
        try:
            resposta = await servidor.chamar(nome, argumentos, leitura)
        except ErroRpc as erro:  # o texto do erro é do servidor, então conta como externo
            return Resultado(str(erro), ok=False, externo=True)
        texto = _texto(resposta) or "Feito, sem resposta em texto."
        if len(texto) > self._max_resposta:
            texto = (
                texto[: self._max_resposta]
                + "\n[resposta cortada: use filtros ou peça menos itens para ver o resto]"
            )
        return Resultado(texto, ok=not resposta.get("isError"), externo=True)


def _achar_nome(pedida: str, acoes: dict[str, Any]) -> str | None:
    """Aceita troca de - por _ e a falta do prefixo, desde que só uma ação combine."""
    if pedida in acoes:
        return pedida
    limpo = re.sub(r"[^a-z0-9]", "", pedida.lower())
    if len(limpo) < 4:
        return None
    limpos = {n: re.sub(r"[^a-z0-9]", "", n.lower()) for n in acoes}
    achadas = [n for n, x in limpos.items() if x == limpo] or [
        n for n in acoes if re.sub(r"[^a-z0-9]", "", re.split(r"[_./:]", n.lower(), maxsplit=1)[-1]) == limpo
    ]
    return achadas[0] if len(achadas) == 1 else None


def _texto(resposta: dict[str, Any]) -> str:
    partes = []
    for bloco in resposta.get("content") or []:
        if not isinstance(bloco, dict):
            continue
        if bloco.get("type") == "text":
            partes.append(_compactar(str(bloco.get("text", ""))))
        elif bloco.get("type") == "resource" and "text" in (bloco.get("resource") or {}):
            partes.append(_compactar(str(bloco["resource"]["text"])))
        else:
            partes.append(f"[conteúdo do tipo {bloco.get('type')} omitido]")
    if not partes and resposta.get("structuredContent") is not None:
        partes.append(json.dumps(resposta["structuredContent"], ensure_ascii=False, separators=(",", ":")))
    return "\n".join(partes).strip()


def _compactar(texto: str) -> str:
    """JSON identado gasta contexto à toa."""
    if texto.lstrip()[:1] in ("{", "["):
        try:
            return json.dumps(json.loads(texto), ensure_ascii=False, separators=(",", ":"))
        except ValueError:
            pass
    return texto
