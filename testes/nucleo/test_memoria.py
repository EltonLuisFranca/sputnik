from __future__ import annotations

import stat

import pytest

from cerebro import memoria as mod
from cerebro.contratos import ErroDeFerramenta, Resultado, Risco
from cerebro.memoria import APRENDIDAS, SEMPRE, Memoria, pediu, perguntou
from cerebro.nucleo.contexto import Msg, do_resultado
from cerebro.nucleo.filtro import Chamada
from cerebro.nucleo.politica import RECUSADO
from falsos_nucleo import ModeloFalso, ate, chamar, dizer

RUIM, BOM = ["ffmpeg", "-i", "~/Videos/aula.mp4"], ["ffmpeg", "-i", "~/Videos/aula 01.mp4"]


@pytest.fixture
def memoria(tmp_path):
    m = Memoria(tmp_path / "memoria")
    m.iniciar()
    return m


def passos(*usos) -> list[Msg]:
    """(ferramenta, argumentos, deu certo ou o Resultado)."""
    msgs = [Msg("user", "x")]
    for nome, args, r in usos:
        c = Chamada(nome, args)
        msgs += [Msg("assistant", "", chamadas=[c]), do_resultado(c, r if isinstance(r, Resultado) else Resultado("saída", ok=r))]
    return [*msgs, Msg("assistant", "Pronto.")]


def cmd(argumentos, r, **mais):
    return "executar", {"argumentos": argumentos, **mais}, r


def test_aprende_a_correcao_e_a_traz_num_pedido_parecido(memoria):
    memoria.aprender("Converte o vídeo da aula para mp3", passos(cmd(RUIM, False), ("investigar", {}, True), cmd(BOM, True)))
    lembrado = memoria.combina("sputnik, converter o video aula em mp3 de novo")
    assert "aula 01.mp4" in lembrado and "Falhou" not in lembrado and "aula.mp4" not in lembrado
    assert not memoria.combina("Que horas são?") and not memoria.combina("abre o vídeo do YouTube") and not memoria.combina("")
    antes = (memoria.pasta / "aprendi.md").read_text()
    memoria.aprender("Converte a aula", passos(cmd(RUIM, False), cmd(BOM, True)))
    assert (memoria.pasta / "aprendi.md").read_text() == antes      # a mesma correção não entra duas vezes
    memoria.aprender("Converte o vídeo da aula para mp3", passos(cmd(BOM, False), cmd(["ffmpeg", "novo"], True)))
    aprendidas = memoria._linhas(memoria.pasta / "aprendi.md")
    assert len(aprendidas) == 1 and "novo" in aprendidas[0]         # no mesmo pedido, vale a correção mais nova
    assert stat.S_IMODE((memoria.pasta / "aprendi.md").stat().st_mode) == 0o600


@pytest.mark.parametrize("usos", [
    [cmd(BOM, True)],                                                       # nada falhou
    [cmd(RUIM, False)], [cmd(RUIM, False), cmd(BOM, True), cmd(RUIM, False)],     # terminou mal
    [cmd(RUIM, False), cmd(BOM, RECUSADO)], [cmd(RUIM, RECUSADO), cmd(BOM, True)],
    [("ler_pagina", {}, True), cmd(RUIM, False), cmd(BOM, True)],             # veio de fora
    [("whatsapp_ler", {}, True), cmd(RUIM, False), cmd(BOM, True)],
    [cmd(RUIM, False), cmd(["curl", "-H", "Authorization: Bearer abcdef123456789"], True)],
    [cmd(["login", "--senha", "x"], False), cmd(BOM, True)], [cmd(RUIM, False), cmd(["x", "--k=Abcd1234!z"], True)],
    [cmd(RUIM, False), cmd(["echo", "a" * 2000], True)]])
def test_nao_aprende(memoria, usos):
    memoria.aprender("Converte a aula", passos(*usos))
    assert not memoria._linhas(memoria.pasta / "aprendi.md")


def test_aprendi_tem_limite_e_respeita_o_que_a_pessoa_escreveu(memoria):
    arquivo = memoria.pasta / "aprendi.md"
    arquivo.write_text("# Título\nlinha dela\n" + "".join(f"- lembrança {n}\n" for n in range(APRENDIDAS + 5)))
    memoria.aprender("Converte a aula", passos(cmd(RUIM, False), cmd(BOM, True)))
    linhas = arquivo.read_text().splitlines()
    assert linhas[:2] == ["# Título", "linha dela"] and "aula 01" in linhas[-1]
    assert sum(li.startswith("- ") for li in linhas) == APRENDIDAS and "- lembrança 5" not in linhas


def test_guardar_e_apagar_mostram_o_texto_exato(memoria):
    mostra, fazer = memoria.preparar("Sputnik, lembra que eu prefiro respostas  curtas\u202e")
    assert mostra.risco == Risco.SEMPRE and mostra.detalhe == "Eu prefiro respostas curtas⟨U+202E⟩" and memoria.sobre() == ""
    memoria.preparar("lembra que eu prefiro respostas curtas")[1]()
    assert "- Eu prefiro respostas curtas" in memoria.sobre() and "respostas curtas" in memoria.contar()[0]
    for pedido, motivo in (("lembra que a senha do wifi é girassol", "Senhas"), ("lembra que o código é Xk29!fpqL0", "Senhas"),
                           ("lembra que eu prefiro respostas curtas", "já sei"), ("esquece que eu moro longe", "Não achei")):
        with pytest.raises(ErroDeFerramenta, match=motivo):
            memoria.preparar(pedido)
    mostra, fazer = memoria.preparar("esquece que eu prefiro respostas curtas")
    assert mostra.detalhe == "Eu prefiro respostas curtas"
    fazer()
    assert memoria.sobre() == "" and "# Sobre você" in (memoria.pasta / "sobre-voce.md").read_text()


@pytest.mark.parametrize("dito, acao", [
    ("Lembra que eu prefiro respostas curtas", "guardar"), ("Pode me chamar de Capitão.", "guardar"), ("Meu nome é Ana", "guardar"),
    ("Sputnik, quando eu falar projeto da loja, é o ecommerce-novo", "guardar"), ("Eu não gosto que você abra o Chrome", "guardar"),
    ("A partir de agora, usa sempre o Zen", "guardar"), ("Nunca abre o Chrome", "guardar"), ("Guarda na memória que eu moro em Recife", "guardar"),
    ("Esquece que eu não gosto do Chrome", "apagar"), ("esquece o que eu falei sobre o Chrome", "apagar"), ("apaga da memória o Chrome", "apagar"),
    ("Hoje eu estou cansado", ""), ("Não gostei dessa resposta", ""), ("Qual a capital da França?", ""), ("Abre o YouTube", ""),
    ("Me lembra que amanhã tem médico", ""), ("Lembra que ontem eu te pedi um arquivo?", ""), ("Prefiro o segundo", ""), ("esquece", ""),
    ("Eu gosto de rock, toca uma música", ""), ("Anota que o portão usa pilha pequena", ""), ("Apaga a pasta memória", ""),
    ("Chama o Claude no projeto", ""), ("Lembra que " + "x" * 300, "")])
def test_frases_que_mexem_na_memoria(dito, acao):
    assert pediu(dito) == acao


@pytest.mark.parametrize("dito, e", [
    ("O que você sabe sobre mim?", True), ("Sputnik, o que você lembra de mim", True), ("me fala o que você tem na sua memória", True),
    ("o que você aprendeu até agora?", True), ("O que você sabe fazer?", False), ("o que você sabe sobre a França?", False),
    ("o que você tem de memória livre", False)])
def test_pergunta_sobre_a_memoria(dito, e):
    assert perguntou(dito) is e


def test_o_que_a_pessoa_edita_vale_na_hora_e_o_excesso_vira_busca(memoria):
    (memoria.pasta / "sobre-voce.md").write_text("# T\n> nota\nGosta de café\n" + "x" * SEMPRE + "\nA impressora do escritório é a Brother\n")
    assert "café" in memoria.sobre() and "nota" not in memoria.sobre() and "Brother" not in memoria.sobre()
    (memoria.pasta / "casa.md").write_text("O portão da garagem usa pilha A23\n")
    assert "Brother" in memoria.combina("qual a impressora do escritório?") and "A23" in memoria.combina("que pilha vai no portão?")


async def test_no_pedido_de_verdade(montar, registro):
    f = registro.fazer("executar", executar=lambda a, c: _responder(a))
    modelo = ModeloFalso([chamar("executar", argumentos=RUIM), chamar("executar", argumentos=BOM), dizer("Converti."), dizer("Oi.")])
    c, card = await montar(modelo, [f])
    (c.memoria.pasta / "sobre-voce.md").write_text("Quer ser chamada de Capitã\n")
    card.mandar(t="pedido", texto="converte o vídeo da aula")
    await ate(lambda: "Converti." in card.texto() and not c.maestro.atendimentos)
    assert "Capitã" in modelo.vistos[0][0]["content"] and "Da sua memória" not in str(modelo.vistos[0])
    card.mandar(t="pedido", texto="converte o vídeo da aula outra vez")
    await ate(lambda: len(modelo.vistos) == 4)
    assert "aula 01.mp4" in modelo.vistos[3][-2]["content"]
    await ate(lambda: not c.maestro.atendimentos)
    card.limpar()
    card.mandar(t="pedido", texto="o que você sabe sobre mim?")
    await ate(lambda: "Capitã" in card.texto())
    assert len(modelo.vistos) == 4 and "aprendi 1 coisa trabalhando" in card.texto()
    for ok, dito in ((False, "deixei como estava"), (True, "Vou lembrar")):
        card.limpar()
        card.mandar(t="pedido", texto="lembra que eu moro em Recife")
        pergunta = await card.tipo("confirmar")
        assert pergunta["detalhe"] == "Eu moro em Recife" and "Recife" not in c.memoria.sobre()
        card.mandar(t="resposta", id=pergunta["id"], ok=ok)
        await ate(lambda: dito in card.texto())
    assert "Eu moro em Recife" in c.memoria.sobre() and len(modelo.vistos) == 4     # nada disso passou pelo modelo


async def test_desligada_nao_cria_nada(montar, registro):
    c, _ = await montar(ModeloFalso(), [], memoria={"ativa": False})
    assert c.memoria is None and not (c._pasta_estado / "memoria").exists()


async def _responder(args):
    return Resultado("feito") if args["argumentos"] == BOM else Resultado("No such file", ok=False)


def test_pasta_que_nao_da_para_criar_nao_derruba(tmp_path):
    (tmp_path / "x").write_text("")
    m = Memoria(tmp_path / "x" / "memoria")
    m.iniciar()
    assert m.sobre() == m.combina("qualquer pedido aqui") == "" and mod.SEMPRE
