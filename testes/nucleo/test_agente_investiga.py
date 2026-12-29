from __future__ import annotations

import pytest
from falsos_nucleo import ModeloFalso, chamar, dizer

from cerebro.contratos import Resultado
from cerebro.nucleo.agente import _FAZENDO, _PROMETEU, _sensatas, conduzir, sem_base
from cerebro.nucleo.contexto import Msg
from cerebro.nucleo.filtro import Chamada
from cerebro.nucleo.modelo import AO_VIVO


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
