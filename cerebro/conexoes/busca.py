"""Busca de ações por palavras: sem acento, com radical aproximado e sinônimos simples."""

from __future__ import annotations

import math
import re
import unicodedata
from functools import lru_cache
from typing import Any

IGNORAR = frozenset(
    "a o as os um uma uns de do da dos das no na nos nas em com por para pra pelo pela que qual e ou "
    "ao meu minha meus minhas seu sua esse essa este esta isso eu me se the of to for and in an on by "
    "is it this that with from".split()
)

# Palavras equivalentes, já sem acento. O pedido vem em português e os nomes costumam ser em inglês.
SINONIMOS = [
    frozenset(grupo.split())
    for grupo in (
        "listar lista ver veja mostrar mostre exibir consultar quais quanto quanta quantos list get show",
        "criar crie adicionar adicione cadastrar registrar registre lancar lance anotar anote novo nova "
        "create add new log insert",
        "mudar mude alterar altere editar edite atualizar atualize corrigir renomear trocar update edit "
        "set change",
        "apagar apague excluir exclua remover remova deletar delete remove destroy",
        "buscar procurar pesquisar encontrar search find",
        "enviar mandar envie mande send",
        "cancelar cancele cancel",
        "gasto gastos gastei gastar despesa compra comprei paguei expense transaction lancamento",
        "receita recebi ganhei entrada income transaction lancamento",
        "pagar pague paga pay payment pagamento",
        "receber recebiveis deve devem devedor receivables",
        "concluir concluida terminar finalizar feito done complete update",
        "transferir transferencia transfer",
        "conta contas banco saldo account balance",
        "cartao fatura card invoice credito",
        "parcela parcelas parcelamento parcelado installment",
        "fixa fixas fixo recorrente mensalidade assinatura recurring subscription",
        "categoria orcamento category budget limit limite",
        "caixinha cofrinho meta reserva envelope goal",
        "guardar depositar deposit save",
        "resgatar retirar sacar withdraw",
        "tarefa pendencia afazer lembrete task todo",
        "patrimonio bens dividas balance sheet",
        "investimento acao acoes ativo carteira asset portfolio",
        "dividendo provento rendimento dividend earning",
        "previsao projecao futuro forecast",
        "resumo relatorio total summary report overview",
        "mes mensal month monthly",
        "projeto project",
        "entrega delivery",
        "trabalho servico job",
        "nota anotacao note",
        "documento arquivo document file",
        "hora horas tempo cronometro time timer hours",
        "cliente contato customer client contact",
        "agenda evento compromisso reuniao calendar event meeting",
        "mensagem recado message",
        "produto product",
        "pedido order",
        "usuario pessoa user person",
    )
]
APAGAR = next(g for g in SINONIMOS if "apagar" in g)


@lru_cache(maxsize=4096)
def palavras(texto: str) -> tuple[str, ...]:
    texto = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", texto)
    texto = unicodedata.normalize("NFD", texto).encode("ascii", "ignore").decode().lower()
    return tuple(p for p in re.findall(r"[a-z0-9]+", texto) if p not in IGNORAR)


def _parecidas(a: str, b: str) -> bool:
    if a.rstrip("s") == b.rstrip("s"):
        return True
    menor, maior = sorted((len(a), len(b)))
    comum = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), menor)
    return comum >= max(5, menor - 1) or (comum == menor >= 4 and maior - menor <= 2)


def _equivalentes(palavra: str) -> set[str]:
    iguais = {palavra}
    for grupo in SINONIMOS:
        if palavra in grupo or any(_parecidas(palavra, p) for p in grupo):
            iguais |= grupo
    return iguais


def _nota(procuradas: set[str], direta: str, texto: str) -> float:
    notas = [
        1.0 if _parecidas(direta, p) else 0.8
        for p in palavras(texto)
        if _parecidas(direta, p) or any(_parecidas(p, q) for q in procuradas)
    ]
    # Repetição desempata: em `projetos_list-projects`, o prefixo sozinho não basta.
    return max(notas) + 0.1 * min(len(notas) - 1, 3) if notas else 0.0


def buscar(acoes: dict[str, dict[str, Any]], consulta: str) -> list[str]:
    """Nomes das ações que combinam com a consulta, da melhor para a pior."""
    termos = list(dict.fromkeys(palavras(consulta)))
    notas = dict.fromkeys(acoes, 0.0)
    for termo in termos:
        procuradas = _equivalentes(termo)
        parciais: dict[str, float] = {}
        for nome, acao in acoes.items():
            campos = (acao.get("inputSchema") or {}).get("properties") or {}
            anotacoes = acao.get("annotations") or {}
            nota = max(
                3.0 * _nota(procuradas, termo, nome),
                2.0 * _nota(procuradas, termo, str(acao.get("title") or anotacoes.get("title") or "")),
                1.0 * _nota(procuradas, termo, str(acao.get("description") or "")[:400]),
                0.4 * _nota(procuradas, termo, " ".join(campos)),
            )
            if nota:
                parciais[nome] = nota
        if parciais:
            raridade = math.log(1 + len(acoes) / len(parciais))
            for nome, nota in parciais.items():
                notas[nome] += nota * raridade
    if not any(t in APAGAR for t in termos):  # apagar só aparece na frente quando foi pedido
        for nome in notas:
            if set(palavras(nome)) & APAGAR:
                notas[nome] *= 0.4
    melhores = sorted((n for n in notas if notas[n] > 0), key=lambda n: (-notas[n], len(n)))
    return [n for n in melhores if notas[n] >= 0.25 * notas[melhores[0]]]
