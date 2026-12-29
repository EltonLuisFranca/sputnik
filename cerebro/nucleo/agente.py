"""O laço comum à conversa e às tarefas: perguntar ao modelo, rodar ferramentas, repetir."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from cerebro.contratos import Ferramenta, Fonte, Resultado
from cerebro.nucleo.contexto import Msg, do_resultado
from cerebro.nucleo.filtro import Chamada
from cerebro.nucleo.modelo import Geracao, Modelo
from cerebro.nucleo.politica import FALHAS_IGUAIS, DesistiuPorFalhas, Executor, Sessao

CHAMADAS_POR_PASSO = 8
# Anunciar o próximo passo e parar por aí: "vou olhar os registros."
_PROMETEU = re.compile(r"\b(?:vou|deixa eu|deixe-me|preciso) (?:\w+ ){0,2}?(?:ver|olhar|procurar|verificar|buscar|conferir|checar|"
                       r"investigar|tentar|analisar)\b[^.!?]*[.!…]*\s*$|\b(?:procurando|verificando|investigando)\b[^.!?]*[.…]*\s*$", re.I)


async def conduzir(modelo: Modelo, executor: Executor, sessao: Sessao, ferramentas: Sequence[Ferramenta], *,
                   montar: Callable[[], list[dict[str, Any]]], anotar: Callable[[Msg], None],
                   passos: int, prioridade: int, fontes: dict[str, Fonte],
                   ao_texto: Callable[[str], None] | None = None,
                   ao_agir: Callable[[list[Chamada]], None] | None = None) -> str:
    """Devolve o texto final. Pode levantar DesistiuPorFalhas e os erros do modelo."""
    malformadas = vazias = prometidas = 0
    julgar: dict[str, bool] = {}
    for passo in range(passos):
        ultimo = passo == passos - 1
        if ultimo and passo:
            anotar(Msg("user", "[Aviso do sistema] Acabaram os passos. Responda agora com o que já tem e diga o que faltou."))
        g: Geracao = await modelo.gerar(montar(), () if ultimo and passo else ferramentas,
                                        prioridade=prioridade, ao_texto=ao_texto, **julgar)
        if g.chamadas and not (ultimo and passo):
            chamadas = g.chamadas[:CHAMADAS_POR_PASSO]
            # Sem raciocinar, o modelo pequeno aceitava o primeiro resultado, mesmo vazio, como resposta.
            julgar = {"pensar": True} if any(c.nome == "investigar" for c in chamadas) else {}
            anotar(Msg("assistant", g.texto, chamadas=chamadas))
            if ao_agir:
                ao_agir(chamadas)

            def terminou(c: Chamada, r: Resultado) -> None:
                anotar(do_resultado(c, r))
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
            if julgar and not ultimo and prometidas < 2 and _PROMETEU.search(g.texto):
                prometidas += 1
                anotar(Msg("user", "[Aviso do sistema] Você disse que ia olhar e não olhou. Chame investigar agora, com um "
                                   "comando diferente dos anteriores, ou dê a resposta final."))
                continue
            return g.texto
        vazias += 1
        if vazias > 1:
            break
    return ""
