"""Transcrição de verdade, na CPU e, se houver o programa, na placa."""

import numpy as np
import pytest

from cerebro.voz.ajustes import Ajustes
from cerebro.voz.texto_ouvido import inventado, simples, tirar_nome
from cerebro.voz.transcricao import FasterWhisper, WhisperCpp

from .conftest import fala, juntar, silencio

A = Ajustes()


def na_cpu():
    return FasterWhisper(A.modelo(A.modelo_cpu), A.palavras)


def na_placa():
    return WhisperCpp(A.programa_whisper, A.modelo(A.modelo_placa), A.palavras)


@pytest.fixture(scope="module", params=[
    pytest.param(na_cpu, marks=pytest.mark.skipif(
        not A.modelo(A.modelo_cpu).is_dir(), reason="sem o modelo da CPU")),
    pytest.param(na_placa, marks=pytest.mark.skipif(
        not (A.programa_whisper.is_file() and A.modelo(A.modelo_placa).is_file()),
        reason="sem o whisper-server")),
])
def transcritor(request):
    t = request.param()
    t.carregar()
    yield t
    t.encerrar()


def test_frase_emendada(transcritor):
    r = transcritor.transcrever(juntar(silencio(0.3), fala("emendada"), silencio(0.3)))
    assert not inventado(r.texto, r.confianca, A.confianca_minima, transcritor.dica)
    assert "navegador" in simples(tirar_nome(r.texto, A.nomes, True))


def test_reabre_se_o_servidor_cair(transcritor):
    if not isinstance(transcritor, WhisperCpp):
        pytest.skip("só no whisper.cpp")
    transcritor._processo.kill()
    transcritor._processo.wait()
    assert transcritor.transcrever(juntar(silencio(0.3), fala("pergunta"))).texto


def test_ruido_nao_vira_pedido(transcritor):
    acaso = np.random.default_rng(3)
    for forca in (50, 600, 5000):
        x = acaso.normal(0, forca, 32000).astype(np.int16)
        r = transcritor.transcrever(x)
        assert inventado(r.texto, r.confianca, A.confianca_minima, transcritor.dica), r
