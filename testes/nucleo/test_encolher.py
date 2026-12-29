from cerebro.nucleo.contexto import Msg, encolher


def test_o_resultado_mais_novo_perde_so_o_que_nao_cabe():
    msgs = [Msg("user", "oi"), Msg("tool", "a" * 5000), Msg("tool", "b" * 5000)]
    encolher(msgs, 4000)
    assert len(msgs[1].texto) < 400 and 3300 < msgs[2].texto.count("b") < 4000
    assert sum(m.tamanho for m in msgs) <= 4000


def test_so_o_antigo_cede_quando_basta():
    msgs = [Msg("tool", "a" * 5000), Msg("tool", "b" * 5000)]
    encolher(msgs, 7000)
    assert msgs[1].texto == "b" * 5000
