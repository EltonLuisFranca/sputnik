"""Contrato entre os módulos do cérebro. Mudou aqui, mude em docs/modulos.md.

Nenhum módulo importa outro diretamente: todos dependem só deste arquivo, e quem os liga é o
núcleo (`cerebro/app.py`).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol


class Risco(StrEnum):
    LEITURA = "leitura"          # direto
    REVERSIVEL = "reversivel"    # direto
    MUDA = "muda"                # confirma
    ROOT = "root"                # conforme o modo; sempre confirma com conteúdo externo
    SEMPRE = "sempre"            # confirma em qualquer modo, sem opção de liberar


@dataclass(frozen=True)
class Fonte:
    titulo: str
    url: str


@dataclass(frozen=True)
class Resultado:
    """O que volta ao modelo. `externo` marca texto vindo de fora (página, busca, arquivo baixado,
    servidor MCP, Claude): a marca contamina a conversa e é controlada em código."""

    texto: str
    ok: bool = True
    externo: bool = False
    fontes: tuple[Fonte, ...] = ()


@dataclass(frozen=True)
class PedidoConfirmacao:
    risco: Risco
    resumo: str      # frase curta para a pessoa
    detalhe: str     # a ação EXATA que será executada, inteira
    expira_s: int = 60


@dataclass
class Contexto:
    """Criado pelo núcleo para cada conversa ou tarefa. Cancelar é cancelar a corrotina: a
    ferramenta trata CancelledError encerrando processos filhos e downloads, e o propaga."""

    externo: bool
    confirmar: Callable[[PedidoConfirmacao], Awaitable[bool]]
    informar: Callable[[str, float | None], None]    # passo atual, progresso de 0 a 1 ou None
    urls_do_usuario: frozenset[str] = frozenset()    # endereços que a própria pessoa escreveu
    mostrar: Callable[[dict[str, Any]], None] = field(default=lambda msg: None)    # mensagem ao card


@dataclass(frozen=True)
class Ferramenta:
    nome: str
    descricao: str                       # em português, curta, dizendo QUANDO usar
    parametros: dict[str, Any]           # JSON Schema do objeto de argumentos
    executar: Callable[[dict[str, Any], Contexto], Awaitable[Resultado]]
    risco: Risco | Callable[[dict[str, Any]], Risco]
    # argumentos -> (resumo, detalhe exato). Obrigatório quando o risco pode pedir confirmação.
    descrever: Callable[[dict[str, Any]], tuple[str, str]] | None = None
    grupo: str = "geral"                 # o núcleo oferece ao modelo só os grupos pertinentes
    demorada: bool = False               # deve rodar como tarefa de fundo
    limite_s: float = 60
    privada: bool = False                # conversa, dinheiro, texto copiado: o que sai dela não vai ao histórico
    # Recurso disputado ("pacman", caminho do arquivo): mesma chave roda em fila.
    recurso: Callable[[dict[str, Any]], str | None] | None = None


class ErroDeFerramenta(Exception):
    """Erro previsto. A mensagem volta ao modelo em português claro. `externo` marca erro que
    repete texto vindo de fora, com o mesmo efeito de `Resultado.externo`."""

    def __init__(self, mensagem: str = "", *, externo: bool = False) -> None:
        super().__init__(mensagem)
        self.externo = externo


class OuvinteVoz(Protocol):
    """O que o módulo de voz avisa ao núcleo. Tudo chega no laço asyncio do núcleo."""

    def onda(self, bandas: list[float], voz: bool) -> None: ...
    def percebeu(self, falando: bool) -> None: ...       # voz antes da ativação
    def ativou(self) -> None: ...                        # palavra de ativação ou tecla
    def ouviu(self, texto: str, comigo: bool) -> None: ...  # o que entendeu ao procurar o nome; só para o debug
    def parcial(self, texto: str) -> None: ...
    def frase(self, texto: str) -> None: ...             # fala completa, sem a palavra de ativação
    # Ativou e ninguém falou, ou nada confiável. Com motivo quando a pessoa chamou de propósito.
    def desistiu(self, motivo: str = "") -> None: ...
    def continua(self, segundos: float) -> None: ...     # era só um ruído: a janela de conversa segue
    def falando(self, ligado: bool) -> None: ...         # o assistente começou ou parou de falar
    def interrompido(self) -> None: ...                  # a pessoa falou por cima
    def microfone(self, disponivel: bool, motivo: str) -> None: ...


class Voz(Protocol):
    async def iniciar(self, ouvinte: OuvinteVoz) -> None: ...
    async def encerrar(self) -> None: ...
    async def mudo(self, ligado: bool) -> None: ...          # ligado mata a captura de verdade
    async def falar_segurando(self, ligado: bool) -> None: ...
    async def ouvir(self, segundos: float) -> None: ...      # clique: a próxima fala dispensa o nome
    async def ditar(self, ligado: bool) -> bool: ...         # cada fala vira `frase`, sem nome nem fim
    async def dizer(self, texto: str) -> None: ...           # enfileira uma frase
    async def calar(self) -> None: ...                       # para na hora e esvazia a fila
    async def abrir_janela(self, segundos: float) -> None: ...  # continuação sem ativação
    def esperar(self, nomes: list[str]) -> None: ...         # nomes que a pessoa pode dizer agora
