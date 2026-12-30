from __future__ import annotations

import pytest
from falsos_nucleo import ModeloFalso, chamar, dizer

from cerebro.contratos import Resultado
from cerebro.nucleo.agente import _FAZENDO, _PROMETEU, TENTATIVAS, _sensatas, conduzir, sem_base
from cerebro.nucleo.contexto import CORRIGIR, Msg
from cerebro.nucleo.filtro import Chamada
from cerebro.nucleo.modelo import AO_VIVO
from cerebro.nucleo.politica import RECUSADO


@pytest.mark.parametrize("texto, promete", [
    ("O serviço falhou. Vou olhar os registros do sistema para ver o que aconteceu.", True),
    ("Vou tentar de outro jeito", True), ("Procurando o código dos olhos", True),
    ("Vou ver nos registros. Achei: a pasta do projeto não existe mais.", False),
    ("Falta a pasta do projeto. Quer que eu crie?", False)])
def test_prometer_nao_e_responder(texto, promete):
    assert bool(_PROMETEU.search(texto)) is promete


def test_passos_adiantados_num_site():
    def nav(acao, **a):
        return Chamada("navegar", {"acao": acao, **a})
    abrir, buscar, ler = nav("abrir", endereco="x"), nav("escrever", texto="y"), nav("ler")
    assert _sensatas([abrir, buscar, ler, abrir, ler]) == [abrir, buscar, ler]
    assert _sensatas([abrir, nav("clicar", numero=3), ler]) == [abrir]
    assert _sensatas([nav("clicar", numero=3)]) == [nav("clicar", numero=3)]


@pytest.mark.parametrize("resposta, faltam", [
    ("Ele nasceu em Palmira, Minas Gerais, no Império do Brasil, em 1873.", []),
    ("Ele nasceu em Petrópolis, no Rio de Janeiro.", ["Petrópolis"]),
    ("O mais barato custa R$ 1.080,00.", []), ("O mais barato custa R$ 1.090,00.", ["1.090,00"]),
    ("Não encontrei essa informação.", [])])
def test_resposta_sem_base_no_que_foi_lido(resposta, faltam):
    lido = "Born 20 July 1873 Palmira, Minas Gerais, Empire of Brazil. Died Rio de Janeiro. Teclado R$ 1.080"
    assert sem_base(resposta, lido) == faltam


async def test_resposta_de_memoria_volta_a_pagina_antes_de_sair():
    class Paginas:
        async def executar_varias(self, ferramentas, chamadas, sessao, terminou):
            for c in chamadas:
                terminou(c, Resultado("Born in Palmira, Minas Gerais", externo=True))
    msgs, dito = [Msg("user", "onde ele nasceu?")], []
    modelo = ModeloFalso([chamar("navegar", acao="clicar"), dizer("Ele nasceu em Petrópolis."), chamar("navegar", acao="ler"),
                          dizer("Ele nasceu em Palmira.")])
    final = await conduzir(modelo, Paginas(), None, (), montar=lambda: [x for m in msgs for x in m.para_modelo()], anotar=msgs.append,
                           passos=8, prioridade=AO_VIVO, fontes={}, ao_texto=dito.append)
    assert final == "Ele nasceu em Palmira." and "".join(dito).strip() == final


def test_dizer_que_esta_fazendo_nao_e_fazer():
    assert _FAZENDO.search("Aberto o YouTube. Agora abrindo o segundo vídeo que estiver aparecendo.")
    assert not _FAZENDO.search("O vídeo está tocando agora.") and not _FAZENDO.search("Abri. Quer que eu faça mais algo?")


async def test_nota_interna_nunca_e_falada():
    msgs, dito = [Msg("user", "oi")], []
    modelo = ModeloFalso([dizer("Agora: terça-feira, 15:34. Tarefas em andamento: nenhuma."), dizer("Agora sim, oi.")])
    final = await conduzir(modelo, None, None, (), montar=lambda: [x for m in msgs for x in m.para_modelo()], anotar=msgs.append,
                           passos=8, prioridade=AO_VIVO, fontes={}, ao_texto=dito.append)
    assert "".join(dito).strip() == final == "Agora sim, oi."


async def _com_comandos(roteiro, resultados):
    """Roda o laço com resultados combinados. Devolve a resposta, o que o modelo leu e em que passos ele raciocinou."""
    class Comandos:
        async def executar_varias(self, ferramentas, chamadas, sessao, terminou):
            for c in chamadas:
                terminou(c, resultados.pop(0))

    class Modelo(ModeloFalso):
        async def gerar(self, *a, pensar=False, **k):
            pensou.append(pensar)
            return await super().gerar(*a, **k)
    msgs, pensou = [Msg("user", "cria a pasta")], []
    final = await conduzir(Modelo(roteiro), Comandos(), None, (), montar=lambda: [x for m in msgs for x in m.para_modelo()],
                           anotar=msgs.append, passos=12, prioridade=AO_VIVO, fontes={})
    return final, [m.texto for m in msgs if m.papel == "tool"], pensou


async def test_comando_que_falha_e_pensado_e_corrigido():
    ruim, bom = chamar("executar", argumentos=["mkdir", "a/b"]), chamar("executar", argumentos=["mkdir", "-p", "a/b"])
    final, lidos, pensou = await _com_comandos(
        [ruim, dizer("Faltou a pasta de cima. Vou corrigir o comando."), bom, dizer("Criei a pasta.")],
        [Resultado("No such file or directory", ok=False), Resultado("(sem saída)")])
    assert final == "Criei a pasta." and CORRIGIR in lidos[0] and lidos[1] == "(sem saída)"
    assert pensou == [False, True, True, False]     # prometer corrigir não basta; depois que deu certo, responde direto


async def test_recusa_nao_se_corrige_e_as_tentativas_acabam():
    _, lidos, pensou = await _com_comandos([chamar("executar"), dizer("Não foi feito.")], [RECUSADO])
    assert CORRIGIR not in lidos[0] and pensou == [False, False]
    _, lidos, pensou = await _com_comandos([*[chamar("executar", n=n) for n in range(TENTATIVAS)], dizer("Não consegui.")],
                                           [Resultado(f"erro {n}", ok=False) for n in range(TENTATIVAS)])
    assert [CORRIGIR in t for t in lidos] == [True] * (TENTATIVAS - 1) + [False] and pensou[-1] is False
