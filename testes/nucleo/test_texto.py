import pytest

from cerebro.nucleo.fala import Frases, limpar
from cerebro.nucleo.filtro import Chamada, Separador

NOMES = ("pesquisar", "info_sistema")
DISCO = [Chamada("info_sistema", {"tipo": "disco"})]


def passar(texto: str, pedaco: int):
    s = Separador(NOMES)
    visto = "".join(s.alimentar(texto[i:i + pedaco]) for i in range(0, len(texto), pedaco)) + s.terminar()
    return visto, s.chamadas, s.malformada


@pytest.mark.parametrize("pedaco", [1, 3, 7, 1000])
@pytest.mark.parametrize("texto, visto, chamadas, malformada", [
    ('{"name": "info_sistema", "arguments": {"tipo": "disco"}}\n</tool_call>', "", DISCO, False),
    ('<function-call>\n{"name": "info_sistema", "arguments": {"tipo": "disco"}}\n</function-call>', "", DISCO, False),
    ('<tool_call>[{"function": {"name": "info_sistema", "arguments": "{\\"tipo\\": \\"disco\\"}"}}]', "", DISCO, False),
    ('```json\n{"name": "info_sistema", "parameters": {"tipo": "disco"}}\n```', "", DISCO, False),
    ('info_sistema(tipo="disco")', "", DISCO, False),
    ("<function=info_sistema><parameter=tipo>\ndisco\n</parameter></function>", "", DISCO, False),
    ("<think>o usuário quer {algo}</think>\n\nOlá!", "Olá!", [], False),
    ('<function_response>\n{"hora": "19:53"}\n</function_response>\nSão 19h53.', "São 19h53.", [], False),
    ("<think>nunca fecha", "", [], False),
    ('{"name": "info_sistema", "arguments": {"tipo": ', "", [], True),
    ("Use {x} e [1], custa < 5.", "Use {x} e [1], custa < 5.", [], False),
    ("Assim:\n```python\nprint({1: 2})\n```\nfim", "Assim:\n```python\nprint({1: 2})\n```\nfim", [], False),
])
def test_chamada_escrita_como_texto(texto, visto, chamadas, malformada, pedaco):
    resultado = passar(texto, pedaco)
    assert (resultado[0].strip(), *resultado[1:]) == (visto, chamadas, malformada)


def test_fala_limpa():
    assert limpar("## **Oi**, veja [o site](https://a.b/c) em https://x.y/z?q=1 `rm -rf /` 🙂") == "Oi, veja o site em"
    assert limpar("```bash\nls\n```") == ""
    assert limpar("- item *um*") == "item um"


def test_frases_saem_assim_que_ficam_prontas():
    f = Frases()
    assert f.alimentar("O Dr. Silva pagou R$ 5,4") == []
    assert f.alimentar("0. E foi embora") == ["O Dr. Silva pagou R$ 5,40."]
    assert f.terminar() == ["E foi embora"]
