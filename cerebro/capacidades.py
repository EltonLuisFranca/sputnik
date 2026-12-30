"""Responde "o que você consegue fazer?". Sai do que está mesmo ligado, sem o modelo: de memória ele inventava."""

from __future__ import annotations

import re
from collections.abc import Sequence

from cerebro.contratos import Contexto, Ferramenta, Resultado, Risco
from cerebro.ferramentas.comum import objeto
from cerebro.ferramentas.programas import simples

# (ferramentas que precisam existir, como dizer em voz alta, exemplo). Na ordem em que interessa contar.
_LISTA = (
    ({"abrir", "janela"}, "abrir e fechar programas, projetos e sites", "abre o YouTube no Chrome"),
    ({"navegar"}, "navegar em sites com um ponteiro só meu", "entra no site da loja e procura um teclado"),
    ({"youtube"}, "tocar música e vídeo no YouTube", "toca uma música do Linkin Park"),
    ({"ver_tela"}, "ver a sua tela", "olha a minha tela e me diz o que é esse erro"),
    ({"abrir_claude"}, "mandar tarefas para o Claude Code nos seus projetos", "vai no projeto tal e melhora a tela de login"),
    ({"investigar"}, "descobrir coisas no computador", "por que esse serviço está falhando?"),
    ({"pesquisar"}, "pesquisar na internet", "pesquisa qual notebook compensa mais"),
    ({"whatsapp_ler", "whatsapp_enviar"}, "ler e mandar WhatsApp", "avisa fulano que eu chego às três"),
    ({"resumo_do_dia"}, "contar como está o seu dia", "bom dia"),
    ({"posso_comprar"}, "dizer se uma compra cabe no mês", "posso comprar um fone de trezentos reais?"),
    ({"buscar_acao"}, "consultar e registrar coisas nas suas finanças e projetos", "quanto eu gastei este mês?"),
    ({"vigiar_preco"}, "vigiar preços", "me avisa se esse produto baixar"),
    ({"anotacoes"}, "guardar anotações", "anota que o portão usa pilha pequena"),
    ({"cronometro"}, "marcar tempo", "marca dez minutos"),
    ({"aparelho_de_som", "midia"}, "mexer no som e na música", "troca o som para o fone"),
    ({"copiados", "area_de_transferencia"}, "achar o que você copiou", "qual foi o último link que eu copiei?"),
    ({"o_que_eu_faco", "info_sistema"}, "cuidar de várias tarefas ao mesmo tempo", "enquanto isso, pesquisa outra coisa"),
    ({"tela_cheia"}, "abrir em tela cheia", "usa o modo tela cheia"),
)
_SEMPRE = (("escrever o que você dita", "modo ditado"), ("lembrar do que você me conta", "lembra que eu prefiro o Zen"))

_PERGUNTA = re.compile(
    r"^(?:(?:me|entao|e|ai|agora|entendi|sputnik|tudo|quais|qual|voce|pode|consegue|ok|beleza|certo) )*"
    r"(?:(?:me )?(?:fal\w+|diz|diga|dizer|explic\w+|inform\w+|mostr\w+|list\w+|cont\w+) )?(?:(?:me|ai|para mim|pra mim|tudo|todas?|um pouco|as|coisas) )*"
    r"(?:(?:no que|em que|o que|oque|que|quais coisas|tudo que|tudo o que)(?: e)?(?: que)?(?: mais)? (?:voce|vc|ce|tu)(?: ja| mais| ai)* "
    r"(?:pode|consegue|sabe|e capaz de|faz)(?: de)?(?: (?:me ajudar|fazer|faz))?"
    r"|(?:quais )?(?:sao |suas |as |os |seus )*(?:funcoes|funcionalidades|habilidades|capacidades|comandos|recursos)(?: (?:que )?(?:voce|vc) tem)?)"
    r"(?: (?:no geral|em geral|por mim|para mim|pra mim|ai|hoje|agora|tudo|aqui|no computador|no meu computador|no pc))*$")


def perguntou(pedido: str) -> bool:
    return len(pedido) < 120 and bool(_PERGUNTA.match(" ".join(re.findall(r"\w+", simples(pedido)))))


def contar(ferramentas: Sequence[Ferramenta], sem_card: bool = False) -> tuple[str, str]:
    """(o que falar, a lista com exemplos para o card)."""
    nomes = {f.nome for f in ferramentas}
    tem = [(diz, exemplo) for precisa, diz, exemplo in _LISTA if precisa & nomes]
    frases = [diz for diz, _ in tem[:None if sem_card else 6]]
    dito = "Eu consigo " + ", ".join(frases[:-1]) + " e " + frases[-1] + "." if len(frases) > 1 else "Eu consigo conversar com você."
    if len(tem) > 6 and not sem_card:
        dito += " E mais algumas coisas: a lista com exemplos está no card."
    return dito, "\n".join(f"• {diz[0].upper()}{diz[1:]}: \"{exemplo}\"" for diz, exemplo in [*tem, *_SEMPRE])


def ferramenta(todas: Sequence[Ferramenta]) -> Ferramenta:
    async def executar(_: dict, __: Contexto) -> Resultado:
        dito, lista = contar(todas)
        return Resultado(f"{dito}\n{lista}")

    return Ferramenta("o_que_eu_faco", "O que você, o assistente, sabe fazer. Use quando a pessoa perguntar o que você faz, pode ou "
                      "consegue. Nunca responda isso de memória.", objeto({}, []), executar, Risco.LEITURA, grupo="sistema")
