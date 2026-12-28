"""Detector de voz, ativação e onda, com os modelos de verdade."""

import numpy as np
import pytest

from cerebro.voz.ajustes import Ajustes
from cerebro.voz.ativacao import Ativador
from cerebro.voz.captura import Montador
from cerebro.voz.detector import DetectorDeVoz, Trecho
from cerebro.voz.onda import FAIXAS, Onda

from .conftest import digitacao, em_blocos, fala, juntar, precisa_modelos, ruido, silencio, ventilador


@pytest.fixture(scope="module")
def detector():
    return DetectorDeVoz(Ajustes().modelo("silero_vad", ".onnx"))


@pytest.fixture(scope="module")
def ativador():
    return Ativador(Ajustes().modelo("hey_jarvis", ".onnx"))


def notas(detector, x):
    detector.zerar()
    return np.array([detector.probabilidade(b.astype(np.float32) / 32768) for b in em_blocos(x)])


@precisa_modelos
@pytest.mark.parametrize("nome", ["ativacao", "emendada", "pergunta", "sem_chamar"])
def test_vad_passa_de_meio_na_fala(detector, nome):
    p = notas(detector, juntar(silencio(0.5), fala(nome)))
    assert p.max() > 0.9
    assert (p > 0.5).sum() > 15


@precisa_modelos
@pytest.mark.parametrize("gerar", [silencio, ruido, digitacao, ventilador])
def test_vad_fica_quieto_sem_fala(detector, gerar):
    trecho = Trecho(0.5, 0.35, 0.7)
    for n, p in enumerate(notas(detector, gerar(6))):
        trecho.bloco(n, p)
        assert not trecho.ativo


@precisa_modelos
def test_ativacao_so_com_o_nome(ativador):
    def maximo(x):
        ativador.zerar()
        return max(ativador.nota(b.astype(np.float32) / 32768) for b in em_blocos(x))

    assert maximo(juntar(silencio(1), fala("ativacao"), silencio(0.5))) > 0.5
    assert maximo(juntar(silencio(1), fala("emendada"), silencio(0.5))) > 0.5
    for outro in (fala("sem_chamar"), fala("pergunta"), digitacao(4), ruido(4), ventilador(4)):
        assert maximo(juntar(silencio(1), outro, silencio(0.5))) < 0.2


def test_onda_acompanha_o_tom_e_apaga():
    onda = Onda()
    for b in em_blocos(ruido(2, 30)):
        assert max(onda.quadro(b.astype(np.float32) / 32768, False)) == 0
    t = np.arange(16000) / 16000
    tom = (np.sin(2 * np.pi * 1000 * t) * 6000).astype(np.int16)
    quadros = [onda.quadro(b.astype(np.float32) / 32768, True) for b in em_blocos(tom)]
    assert len(quadros[0]) == FAIXAS
    assert quadros[3] and max(quadros[3]) > 0.5  # em menos de 130 ms já se mexeu
    bordas = np.geomspace(80, 6000, FAIXAS + 1)
    assert bordas[int(np.argmax(quadros[-1]))] < 1100 < 1.3 * bordas[int(np.argmax(quadros[-1])) + 1]
    for _ in range(20):
        ultimo = onda.quadro(np.zeros(512, np.float32), False)
    assert max(ultimo) < 0.05


def test_leitura_parcial_vira_bloco_inteiro():
    dados = np.arange(1200, dtype="<i2").tobytes()
    montador, saida = Montador(), []
    for i in range(0, len(dados), 333):
        montador.juntar(dados[i:i + 333])
        while (b := montador.bloco()) is not None:
            saida.append(b)
    assert np.array_equal(np.concatenate(saida), np.arange(1024))
