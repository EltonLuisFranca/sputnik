"""Regras da escuta, com um roteiro de probabilidades no lugar dos modelos."""

import numpy as np
import pytest

from cerebro.voz.ajustes import BLOCO, Ajustes, blocos
from cerebro.voz.escuta import ANEL, NAO_ENTENDEU, Escuta, Fase
from cerebro.voz.transcricao import Transcrito

from .conftest import Ouvinte


class Ativacao:
    def __init__(self, mesa):
        self._mesa = mesa

    def nota(self, _):
        return self._mesa.nota_atual

    def zerar(self):
        pass


class Mesa:
    """Cada bloco leva o seu número no valor das amostras: dá para saber qual áudio foi enviado."""

    def __init__(self, adiar=False, **ajustes):
        self.ouvinte = Ouvinte()
        self.p = self.nota_atual = 0.0
        self.textos = ["Abre o navegador."]
        self.confianca = -0.2
        self.audios, self.trabalhos, self.calou = [], [], 0
        self.n = 0
        self.escuta = Escuta(
            Ajustes(**ajustes), self, Ativacao(self),
            avisar=lambda nome, *a: getattr(self.ouvinte, nome)(*a),
            submeter=self.trabalhos.append if adiar else lambda f: f(),
            transcrever=self._transcrever, calar=self._calar,
        )

    # no papel de detector
    def probabilidade(self, _):
        return self.p

    def zerar(self):
        pass

    def _transcrever(self, audio):
        self.audios.append(audio)
        return Transcrito(self.textos.pop(0) if self.textos else "", self.confianca)

    def _calar(self):
        self.calou += 1

    def passar(self, segundos, p=0.0, nota=0.0):
        self.p = p
        for i in range(blocos(segundos)):
            self.nota_atual = nota if i == 0 else 0.0
            self.n += 1
            self.escuta.bloco(np.full(BLOCO, self.n, np.int16))

    def trechos(self):
        return [(int(a[0]), int(a[-1])) for a in self.audios]


def test_nada_e_transcrito_antes_da_ativacao():
    m = Mesa()
    m.passar(1)
    m.passar(5, 0.9)
    m.passar(2)
    assert m.audios == [] and m.ouvinte.nomes() == []
    assert m.ouvinte.de("percebeu") == [(True,), (False,)]
    assert len(m.escuta._anel) == ANEL and m.escuta._gravacao == []


def test_onda_manda_um_quadro_zerado_e_para():
    m = Mesa()
    m.passar(1)
    assert m.ouvinte.de("onda") == []
    m.passar(1, 0.9)
    m.passar(2)
    ondas = m.ouvinte.de("onda")
    assert [v for _, v in ondas].count(False) == 1
    assert ondas[-1] == ([0.0] * 24, False)


def test_frase_emendada_leva_o_comeco():
    m = Mesa()
    m.textos = ["Hey Jarvis, abre o navegador."]
    m.passar(2)
    m.passar(0.8, 0.9)
    antes = m.n
    m.passar(1.5, 0.9, nota=0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == ["ativou", "frase"]
    assert m.ouvinte.de("frase") == [("Abre o navegador.",)]
    inicio, fim = m.trechos()[-1]
    assert inicio == blocos(2) + 1 - blocos(0.3)              # 300 ms antes da fala
    assert fim == antes + blocos(1.5) + blocos(0.3)           # 300 ms depois


def test_so_o_nome_espera_e_nao_transcreve():
    m = Mesa()
    m.passar(1)
    m.passar(0.8, 0.9)
    m.passar(0.03, 0.9, nota=0.9)
    m.passar(1.5)
    assert m.audios == [] and m.escuta.fase is Fase.AGUARDANDO
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == ["ativou", "frase"]


def test_texto_so_com_o_nome_volta_a_esperar():
    m = Mesa()
    m.textos = ["Ei, Jarvis!", "Que horas são?"]
    m.passar(1)
    m.passar(0.8, 0.9)
    m.passar(0.4, 0.9, nota=0.9)
    m.passar(1.5)
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == ["ativou", "frase"]
    assert m.ouvinte.de("frase") == [("Que horas são?",)]


def test_desiste_em_cinco_segundos():
    m = Mesa()
    m.passar(1)
    m.passar(0.03, 0.9, nota=0.9)
    m.passar(4.9)
    assert m.ouvinte.nomes() == ["ativou"]
    m.passar(0.2)
    assert m.ouvinte.nomes() == ["ativou", "desistiu"]


def test_limite_de_trinta_segundos():
    m = Mesa()
    m.passar(1)
    m.passar(0.03, 0.9, nota=0.9)
    m.passar(29.5, 0.9)
    assert m.audios == []
    m.passar(1.5, 0.9)
    assert len(m.audios) == 1 and len(m.audios[0]) <= 30.1 * 16000


def test_pausa_curta_nao_corta_e_descarta_a_adiantada():
    m = Mesa()
    m.textos = ["Abre o.", "Abre o navegador."]
    m.passar(1)
    m.passar(0.03, 0.9, nota=0.9)
    m.passar(1, 0.9)
    m.passar(0.5)
    assert len(m.audios) == 1 and m.ouvinte.nomes() == ["ativou"]
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.de("frase") == [("Abre o navegador.",)]


def test_leitura_nao_espera_pela_transcricao():
    m = Mesa(adiar=True)
    m.passar(1)
    m.passar(1, 0.9, nota=0.9)
    m.passar(10)
    assert m.escuta.fase is Fase.TRANSCREVENDO and m.ouvinte.nomes() == ["ativou"]
    m.trabalhos.pop()()
    assert m.ouvinte.nomes() == ["ativou", "frase"]


def test_falar_segurando():
    m = Mesa()
    m.passar(2)
    m.escuta.segurar(True)
    m.passar(1, 0.9)
    m.passar(1.2)  # pausa longa não encerra
    m.passar(0.5, 0.9)
    m.escuta.segurar(False)
    assert m.audios == []
    m.passar(0.4, 0.9)
    assert m.ouvinte.nomes() == ["ativou", "frase"]
    assert len(m.audios) == 1


def test_segurar_sem_falar_desiste():
    m = Mesa()
    m.passar(3, 0.9)
    m.passar(1)
    m.escuta.segurar(True)
    m.passar(1)
    m.escuta.segurar(False)
    m.passar(1)
    assert m.audios == [] and m.ouvinte.nomes() == ["ativou", "desistiu"]


def test_janela_de_conversa():
    m = Mesa()
    m.passar(1)
    m.escuta.janela(8)
    m.passar(3)
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == ["ativou", "frase"]
    m.escuta.janela(8)
    m.passar(8.2)
    assert m.ouvinte.nomes()[2:] == ["desistiu"]
    m.passar(1, 0.9)
    m.passar(1)
    assert len(m.audios) == 1


def test_janela_pedida_durante_a_fala_comeca_depois():
    m = Mesa()
    m.escuta.falando(True)
    m.escuta.janela(8)
    m.passar(20)
    assert m.escuta.fase is Fase.REPOUSO
    m.escuta.falando(False)
    assert m.escuta.fase is Fase.AGUARDANDO


def test_interrompe_em_um_quarto_de_segundo():
    m = Mesa()
    m.passar(1)
    m.escuta.falando(True)
    m.passar(0.15, 0.9)
    m.passar(1)
    assert m.calou == 0 and m.ouvinte.de("onda") == []  # a voz dele não acende a onda
    m.passar(0.27, 0.9)
    assert m.calou == 1 and m.ouvinte.nomes() == ["interrompido"]
    m.escuta.falando(False)
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == ["interrompido", "frase"]


def test_reserva_sem_eco_so_interrompe_pelo_nome():
    m = Mesa()
    m.escuta.por_voz = False
    m.passar(1)
    m.escuta.falando(True)
    m.passar(2, 0.9)
    m.passar(0.1, 0.9, nota=0.6)  # passaria no limiar normal
    assert m.calou == 0
    m.passar(0.1, 0.9, nota=0.9)
    assert m.calou == 1 and m.ouvinte.nomes() == ["interrompido", "ativou"]


def test_ignora_ativacao_repetida():
    m = Mesa()
    m.passar(1)
    m.passar(0.03, 0.9, nota=0.9)
    m.passar(0.5, 0.9, nota=0.9)
    assert m.ouvinte.nomes() == ["ativou"]


def test_parar_esquece_o_audio():
    m = Mesa()
    m.passar(1)
    m.passar(1, 0.9, nota=0.9)
    m.escuta.parar()
    assert not m.escuta._anel and not m.escuta._gravacao
    assert m.ouvinte.nomes() == ["ativou", "desistiu"]
    assert m.ouvinte.de("onda")[-1] == ([0.0] * 24, False)


@pytest.mark.parametrize("texto, confianca", [
    ("", -0.1), ("...", -0.1), ("Obrigado.", -0.7), ("Abre o navegador.", -1.5),
    ("Legendas pela comunidade Amara.org", -0.1), ("O que é isso? " * 12, -0.1),
])
def test_descarta_o_que_nao_e_confiavel(texto, confianca):
    m = Mesa()
    m.textos, m.confianca = [texto], confianca
    m.passar(1)
    m.passar(1, 0.9, nota=0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == ["ativou", "desistiu"]


def test_reconhece_o_nome_pela_transcricao():
    m = Mesa()
    m.escuta._pode_espreitar = lambda: True
    m.textos = ["Alô, Sputnik, abre", "Alô, Sputnik, abre o navegador."]
    m.passar(1)
    m.passar(2.5, 0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == ["ativou", "frase"]
    assert m.ouvinte.de("frase") == [("Abre o navegador.",)]


def test_conversa_sem_o_nome_e_descartada():
    m = Mesa()
    m.escuta._pode_espreitar = lambda: True
    m.textos = ["Hoje eu vou", "Hoje eu vou almoçar"] + ["não devia"] * 5
    m.passar(1)
    m.passar(20, 0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == [] and len(m.audios) == 2
    assert max(len(a) for a in m.audios) <= 3.1 * 16000      # nunca passa do começo da fala


def test_clique_dispensa_o_nome_e_avisa_se_nao_entender():
    m = Mesa()
    m.passar(1)
    m.escuta.ouvir(8)
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == ["ativou", "frase"]
    m.confianca = -3
    m.escuta.ouvir(8)
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.de("desistiu") == [(NAO_ENTENDEU,)]


def test_na_conversa_avisa_que_nao_entendeu():
    m = Mesa()
    m.confianca = -3
    m.passar(1)
    m.escuta.janela(8)
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.de("desistiu") == [(NAO_ENTENDEU,)]
    m.escuta.janela(8)          # um ruído curto não merece a pergunta
    m.passar(0.2, 0.9)
    m.passar(1)
    m.escuta.janela(8)          # e o silêncio encerra calado
    m.passar(9)
    assert m.ouvinte.de("desistiu")[1:] == [()]


def test_nome_depois_de_uma_pausa_no_meio_da_fala():
    m = Mesa()
    m.escuta._pode_espreitar = lambda: True
    m.textos = ["Então eu", "Então eu fui", "Sputnik, abre", "Sputnik, abre o navegador."]
    m.passar(1)
    m.passar(6, 0.9)
    m.passar(0.4)       # pausa curta: para o detector, a fala ainda é a mesma
    m.passar(2, 0.9)
    m.passar(1)
    assert m.ouvinte.de("frase") == [("Abre o navegador.",)]


def test_ruido_nao_encerra_a_conversa():
    m = Mesa()
    m.confianca = -3
    m.passar(1)
    m.escuta.janela(8)
    m.passar(0.2, 0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == ["ativou", "continua"]
    m.confianca = -0.2
    m.textos = ["Abre o navegador."]
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.de("frase") == [("Abre o navegador.",)]


def test_ordem_clara_sem_o_nome_so_logo_depois_de_um_pedido():
    m = Mesa(ordens_sem_nome_s=30)
    m.escuta._pode_espreitar = lambda: True
    m.textos = ["Abre a janela"] * 2
    m.passar(1)
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.nomes() == []
    m.escuta.ouvir(8)
    m.textos = ["Que horas são?", "Abre o navegador", "Abre o navegador.", "Eu abri a porta", "Abre a porta"]
    for espera in (1, 1, 1, 40):
        m.passar(1, 0.9)
        m.passar(espera)
    m.passar(1, 0.9)
    m.passar(1)
    assert m.ouvinte.de("frase") == [("Que horas são?",), ("Abre o navegador.",)]


def test_ditado_emenda_as_frases_sem_o_nome():
    m = Mesa()
    m.textos = ["Primeira frase.", "Segunda frase.", "Sputnik aparece no texto."]
    m.passar(1)
    m.escuta.ditar(True)
    for _ in range(3):
        m.passar(1.5, 0.9)
        m.passar(20)            # pausa longa não encerra
    assert [f[0] for f in m.ouvinte.de("frase")] == ["Primeira frase.", "Segunda frase.", "Sputnik aparece no texto."]
    assert not {"ativou", "desistiu"} & set(m.ouvinte.nomes())
    m.escuta.ditar(False)
    m.passar(2, 0.9)
    m.passar(2)
    assert len(m.ouvinte.de("frase")) == 3 and m.escuta._fase is Fase.REPOUSO
