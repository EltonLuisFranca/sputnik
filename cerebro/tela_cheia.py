"""Modo tela cheia: o card abre o mar de partículas e a figura num monitor inteiro. Aqui ficam o
entendimento do pedido, a escolha da tela e a situação, que o card recebe ao se conectar."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco
from cerebro.ferramentas import janelas
from cerebro.ferramentas.comum import objeto, opcao, texto
from cerebro.ferramentas.programas import simples

ACOES = ("abrir", "fechar", "mover")
_DEBUG = re.compile(r"^(?:(?P<liga>lig\w+|ativ\w+|mostr\w+|abr\w+|coloc\w+)|(?:tir\w+|deslig\w+|desativ\w+|escond\w+|fech\w+|sai\w*))"
                    r" (?:(?:o|a|do|de|no|em) )*(?:modo (?:de )?)?(?:debug|debugue|de bug|debag|depuracao)$")

# "Coloca em tela cheia" quase sempre fala do vídeo ou da janela em uso: só vale aqui quando a pessoa diz
# "modo" ou usa um verbo que não cabe a outro programa. O resto fica com o modelo.
_CHEIA = r"(?:full ?screen|ful ?screen|foo ?screen|tela cheia|tela inteira|tela grande)"
_LIGAR = r"(?:usar?|use|abr\w+|ativ\w+|lig\w+|entr\w+|fic\w+|inici\w+|quero|vai|va|pode)"
_NA_TELA = r"(?: (?:n[ao]|em|para [ao]|para|pra|pro) (?P<tela>.{2,40}?))?"
_ABRIR = re.compile(
    rf"^(?:{_LIGAR} )*(?:(?:o|a|em|no|na|para o|pro|para|pra|seu|sua) )*(?:modo (?:de |em )?{_CHEIA}){_NA_TELA}$"
    rf"|^(?:(?:pode )?(?:usar|use|ativa|ativar|ative|entra|entrar|entre|fica|ficar|fique)) (?:(?:o|a|em|no|na|seu|sua) )*{_CHEIA}"
    rf"{_NA_TELA.replace('tela>', 'outra>')}$")
_FECHAR = re.compile(
    rf"^(?:pode )?(?:sai\w*|fech\w+|deslig\w+|desativ\w+|encerr\w+|tir\w+|par\w+) (?:(?:o|a|de|do|da|com|em|seu|sua) )*"
    rf"(?:modo (?:de |em )?)?{_CHEIA}$")
_MOVER = re.compile(r"^(?:vai|va|muda|mude|passa|passe|vem|venha|se move) (?:para|pra|pro|na|no)(?: [ao])? (?P<tela>.{2,40})$")
_ENFEITE = re.compile(r"\b(?:sputnik|por favor|agora|entao|ai|ei|alo|ola)\b")


def entender(pedido: str, ligada: bool) -> tuple[str, str] | None:
    """(ação, tela) quando a frase é claramente sobre este modo."""
    if len(pedido) > 100:
        return None
    t = " ".join(_ENFEITE.sub(" ", " ".join(re.findall(r"\w+", simples(pedido)))).split())
    if m := _ABRIR.match(t):
        return "abrir", m["tela"] or m["outra"] or ""
    if ligada and (m := _DEBUG.match(t)):
        return "debug", "sim" if m["liga"] else ""
    if ligada and _FECHAR.match(t):
        return "fechar", ""
    if ligada and (m := _MOVER.match(t)):
        return "mover", m["tela"]
    return None


class TelaCheia:
    def __init__(self, config: dict[str, Any], apelidos: dict[str, Any], transmitir: Callable[[dict[str, Any]], None],
                 apertada: Callable[[], bool] = lambda: False):
        """`apertada`: a memória de vídeo está no fim? Abrir uma janela nessa hora poderia derrubar a sessão."""
        self._padrao = str(config.get("tela") or "")        # vazio: onde o card estiver
        self._apelidos, self._transmitir, self._apertada = apelidos, transmitir, apertada
        self.ligada, self.tela = False, ""
        self.debug = config.get("debug") is True            # mostra embaixo o que está acontecendo

    def mensagem(self) -> dict[str, Any]:
        return {"t": "tela_cheia", "ligado": self.ligada, "tela": self.tela, "debug": self.debug}

    async def fazer(self, acao: str, tela: str = "") -> str:
        if acao == "debug":
            self.debug = bool(tela)
        elif acao == "fechar":
            if not self.ligada:
                return "O modo tela cheia já está fechado."
            self.ligada = False
        else:
            if self._apertada():
                raise ErroDeFerramenta("A memória da placa de vídeo está no fim. Feche algum programa e peça de novo")
            if tela:
                self.tela = await self._achar(tela)
            elif not self.ligada:
                self.tela = self._padrao
            self.ligada = True
        self._transmitir(self.mensagem())
        return "Modo tela cheia aberto." if self.ligada else "Modo tela cheia fechado."

    async def _achar(self, pedido: str) -> str:
        alvo = " ".join(p for p in simples(pedido).split() if p not in {"a", "o", "tela", "monitor"})
        if self.ligada and self.tela and alvo in {"outra", "outro", "proxima", "proximo"}:
            nomes = [t.nome for t in await janelas.telas()]
            if len(nomes) > 1:
                return nomes[(nomes.index(self.tela) + 1) % len(nomes) if self.tela in nomes else 0]
        return (await janelas.achar_tela(pedido, self._apelidos)).nome

    def ferramentas(self) -> list[Ferramenta]:
        async def executar(args: dict[str, Any], _: Contexto) -> Resultado:
            return Resultado(await self.fazer(opcao(args, "acao", ACOES), texto(args, "tela", 60, "")))

        return [Ferramenta(
            nome="tela_cheia",
            descricao="Abre, fecha ou muda de monitor o modo tela cheia (fullscreen) do PRÓPRIO assistente, com a "
                      "figura de partículas. Não serve para vídeo, navegador nem outro programa.",
            parametros=objeto({"acao": {"type": "string", "enum": list(ACOES)},
                               "tela": {"type": "string", "description": "Monitor, só se a pessoa disser qual"}}, ["acao"]),
            executar=executar, risco=Risco.REVERSIVEL, grupo="sistema", limite_s=8)]
