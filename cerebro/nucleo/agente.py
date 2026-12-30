"""O laço comum à conversa e às tarefas: perguntar ao modelo, rodar ferramentas, repetir."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Sequence
from difflib import get_close_matches
from typing import Any

from cerebro.contratos import Ferramenta, Fonte, Resultado
from cerebro.nucleo.contexto import Msg, do_resultado
from cerebro.nucleo.filtro import Chamada
from cerebro.nucleo.modelo import Geracao, Modelo
from cerebro.nucleo.politica import FALHAS_IGUAIS, RECUSADO, DesistiuPorFalhas, Executor, Sessao

CHAMADAS_POR_PASSO = 8
TENTATIVAS = 4      # comandos que falharam num pedido: cada correção pede outra autorização à pessoa
# Anunciar o próximo passo e parar por aí: "vou olhar os registros."
_PROMETEU = re.compile(r"\b(?:vou|deixa eu|deixe-me|preciso) (?:\w+ ){0,2}?(?:continuar|rolar|clicar|entrar|acessar|pesquisar|ler|ver|olhar|procurar|verificar|buscar|conferir|checar|"
                       r"investigar|tentar|analisar|corrigir|rodar|executar)\b[^.!?]*[.!…]*\s*$|\b(?:procurando|verificando|investigando)\b[^.!?]*[.…]*\s*$", re.I)

# "Aberto. Agora abrindo o segundo vídeo.": disse que fez, sem ter chamado nada.
_FAZENDO = re.compile(r"\bagora,? (?:estou |vou )?(?:abri|clica|busca|procura|coloca|toca|escolhe|pesquisa|entra|acessa)(?:ndo|r)\b[^.!?]*[.!…]*\s*$", re.I)
# Com pedidos acumulados, o modelo já leu em voz alta a nota de data e tarefas que só ele vê.
_ECO = re.compile(r"\s*Agora: \S")


class _SemEco:
    """Deixa o texto passar, menos se começar repetindo a nota interna."""

    def __init__(self, saida: Callable[[str], None]) -> None:
        self._saida, self._inicio, self._passou = saida, "", False

    def __call__(self, pedaco: str) -> None:
        if self._passou:
            return self._saida(pedaco)
        self._inicio += pedaco
        if not "Agora: ".startswith(self._inicio.lstrip()[:7]):
            self._soltar()

    def _soltar(self) -> None:
        self._passou = True
        self._saida(self._inicio)

    def fim(self) -> None:
        if not self._passou and self._inicio and not _ECO.match(self._inicio):
            self._soltar()


def _sensatas(chamadas: list[Chamada]) -> list[Chamada]:
    """Sem repetição. Num site, o passo seguinte só vale se não depender da lista da página nova, que o modelo
    ainda não viu: um número chutado clicaria em qualquer coisa."""
    boas: list[Chamada] = []
    for c in chamadas:
        if c in boas:
            continue
        if c.nome == "navegar" and any(b.nome == "navegar" for b in boas):
            if c.argumentos.get("acao") == "clicar" or c.argumentos.get("acao") == "escrever" and c.argumentos.get("numero"):
                break
        boas.append(c)
    return boas


def _simples(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c)).casefold()


# Palavras com maiúscula que o modelo traduz ou acrescenta sem inventar nada.
_COMUNS = frozenset("imperio republica reino unidos estado estados cidade norte sul leste oeste janeiro fevereiro marco abril maio junho "
                    "julho agosto setembro outubro novembro dezembro segunda terca quarta quinta sexta sabado domingo".split())


def sem_base(resposta: str, lido: str) -> list[str]:
    """Nomes e números da resposta que não estão em nada do que foi lido. O modelo pequeno às vezes responde de
    memória, e errado, com a página certa aberta."""
    lido = _simples(lido)
    palavras, digitos = set(re.findall(r"[^\W\d_]{3,}", lido)), re.sub(r"(?<=\d)[.,\s](?=\d)", "", lido)
    faltam = []
    for frase in re.split(r"(?<=[.!?:])\s+|\n+", resposta):
        for nome in re.findall(r"(?<=[\s(\"“'/-])[A-ZÀ-Ý][^\W\d_]{3,}", frase):       # a primeira palavra tem maiúscula sempre
            n = _simples(nome)
            if n not in palavras and n not in _COMUNS and not get_close_matches(n, palavras, 1, 0.8):
                faltam.append(nome)
    for numero in re.findall(r"\d[\d.,]*\d", resposta):
        n = re.sub(r"[.,]", "", re.sub(r",00$", "", numero))
        if n not in digitos:
            faltam.append(numero)
    return list(dict.fromkeys(faltam))


async def conduzir(modelo: Modelo, executor: Executor, sessao: Sessao, ferramentas: Sequence[Ferramenta], *,
                   montar: Callable[[], list[dict[str, Any]]], anotar: Callable[[Msg], None],
                   passos: int, prioridade: int, fontes: dict[str, Fonte],
                   ao_texto: Callable[[str], None] | None = None,
                   ao_agir: Callable[[list[Chamada]], None] | None = None) -> str:
    """Devolve o texto final. Pode levantar DesistiuPorFalhas e os erros do modelo."""
    malformadas = vazias = prometidas = erros = 0
    julgar: dict[str, bool] = {}
    olhando = navegou = conferida = agiu = ecoou = False
    lido: list[str] = []
    for passo in range(passos):
        ultimo = passo == passos - 1
        if ultimo and passo:
            anotar(Msg("user", "[Aviso do sistema] Acabaram os passos. Responda agora com o que já tem e diga o que faltou."))
        mensagens = montar()
        if not passo:
            lido.append(next((str(m.get("content")) for m in reversed(mensagens) if m.get("role") == "user"), ""))
        # Depois de um site, o texto só sai conferido: falado, não dá para voltar atrás.
        filtro = _SemEco(ao_texto) if ao_texto and not navegou else None
        g: Geracao = await modelo.gerar(mensagens, () if ultimo and passo else ferramentas,
                                        prioridade=prioridade, ao_texto=filtro, **julgar)
        if filtro:
            filtro.fim()
        if _ECO.match(g.texto) and not g.chamadas:
            if ecoou or ultimo:
                return ""
            ecoou = True
            anotar(Msg("user", "[Aviso do sistema] Não repita a data nem os pedidos anteriores. Atenda só ao último pedido da pessoa."))
            continue
        if g.chamadas and not (ultimo and passo):
            chamadas = _sensatas(g.chamadas[:CHAMADAS_POR_PASSO])
            # Sem raciocinar, o modelo pequeno aceitava o primeiro resultado, mesmo vazio, como resposta.
            agiu = True
            olhando = any(c.nome in ("investigar", "navegar") for c in chamadas)
            # Num site, pensa depois de chegar à página; o primeiro passo, abrir, é óbvio.
            julgar = {"pensar": True} if any(c.nome == "investigar" or c.nome == "navegar" and c.argumentos.get("acao") != "abrir"
                                             for c in chamadas) else {}
            anotar(Msg("assistant", g.texto, chamadas=chamadas))
            if navegou and g.texto and ao_texto:
                ao_texto(g.texto)
            navegou = any(c.nome == "navegar" for c in chamadas)
            if ao_agir:
                ao_agir(chamadas)

            def terminou(c: Chamada, r: Resultado) -> None:
                nonlocal erros, olhando, julgar
                corrigir = False
                if c.nome == "executar" and not r.ok and r.texto != RECUSADO.texto:     # um "não" da pessoa não se corrige
                    erros += 1
                    if corrigir := erros < TENTATIVAS:
                        olhando, julgar = True, {"pensar": True}
                anotar(do_resultado(c, r, corrigir))
                lido.append(r.texto)
                for f in r.fontes:
                    fontes.setdefault(f.url, f)

            await executor.executar_varias(ferramentas, chamadas, sessao, terminou)
            continue
        if g.malformada:
            malformadas += 1
            if malformadas >= FALHAS_IGUAIS:
                raise DesistiuPorFalhas("o modelo não conseguiu usar a ferramenta")
            anotar(Msg("user", "[Aviso do sistema] A chamada de ferramenta veio mal escrita e não foi executada. Refaça."))
            continue
        if g.texto:
            anotar(Msg("assistant", g.texto))
            if agiu and not ultimo and not prometidas and _FAZENDO.search(g.texto):
                prometidas = 1
                anotar(Msg("user", "[Aviso do sistema] Isso que você disse que está fazendo já foi feito por uma ferramenta? Se sim, "
                                   "responda só que está pronto. Se não, chame a ferramenta agora; dentro de um site, é navegar."))
                continue
            if olhando and not ultimo and prometidas < 2 and _PROMETEU.search(g.texto):
                prometidas += 1
                anotar(Msg("user", "[Aviso do sistema] Você disse que ia olhar e não olhou. Chame a ferramenta agora, de um "
                                   "jeito diferente dos anteriores, ou dê a resposta final."))
                continue
            if navegou and not ultimo and not conferida and (faltam := sem_base(g.texto, "\n".join(lido))):
                conferida = True
                anotar(Msg("user", f"[Aviso do sistema] Confira antes de responder: {', '.join(faltam[:5])} não está em nada do que você leu. "
                                   "Use navegar com a acao ler e responda pelo que está escrito, ou diga que não encontrou."))
                continue
            if navegou and ao_texto:
                ao_texto(g.texto)
            return g.texto
        vazias += 1
        if vazias > 1:
            break
    return ""
