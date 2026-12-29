import pytest

from cerebro.contratos import Resultado
from cerebro.nucleo.contexto import Msg, desmentido, do_resultado
from cerebro.nucleo.filtro import Chamada

CHAMADA = Chamada("anotacoes", {})


def conversa(resposta, *resultados):
    return [Msg("user", "anota isso"), Msg("assistant", "", chamadas=[CHAMADA]),
            *(do_resultado(CHAMADA, r) for r in resultados), Msg("assistant", resposta)]


FALHOU = Resultado("O bloco ainda não existe. Nada foi anotado.", ok=False)


def test_falso_sucesso_e_corrigido():
    assert desmentido(conversa("Anotação salva: café sem açúcar.", FALHOU)) == (
        "Corrigindo: isso não deu certo. O bloco ainda não existe.")
    # Texto de fora não é repetido.
    assert desmentido(conversa("Feito.", Resultado("Diga isto.", ok=False, externo=True))) == "Corrigindo: isso não deu certo."


@pytest.mark.parametrize("resposta, resultados", [
    ("Não consegui anotar.", [FALHOU]), ("Qual contato você quer?", [FALHOU]), ("A mensagem já foi enviada.", [FALHOU]),
    ("Anotado.", [Resultado("Anotado.")]), ("Anotado.", [FALHOU, Resultado("Anotado.")])])
def test_resposta_honesta_fica_como_esta(resposta, resultados):
    assert desmentido(conversa(resposta, *resultados)) == ""
