"""PipeWire de verdade, sem microfone e sem alto-falante: tudo passa por nós nulos criados aqui e
removidos no fim. Mexe no servidor de som da sessão, então só roda a pedido:

    SPUTNIK_TESTE_SOM=1 pytest testes/voz/test_pipewire.py
"""

import os
import subprocess
import threading
import time

import numpy as np
import pytest

from cerebro.voz import eco
from cerebro.voz.captura import FontePipeWire
from cerebro.voz.fala import SaidaPipeWire

pytestmark = pytest.mark.skipif(
    not os.environ.get("SPUTNIK_TESTE_SOM"), reason="só com SPUTNIK_TESTE_SOM=1"
)

MICROFONE, CAIXA = "sputnik_teste_mic", "sputnik_teste_caixa"


def padroes() -> list[str]:
    return [subprocess.check_output(["pactl", q], text=True)
            for q in ("get-default-sink", "get-default-source")]


@pytest.fixture(scope="module", autouse=True)
def nos_nulos():
    antes = padroes()
    modulos = [
        subprocess.check_output(["pactl", "load-module", "module-null-sink", *opcoes,
                                 "sink_properties=priority.session=0"], text=True).strip()
        for opcoes in ([f"sink_name={MICROFONE}", "media.class=Audio/Source/Virtual",
                        "channel_map=mono"], [f"sink_name={CAIXA}"])
    ]
    time.sleep(0.3)
    try:
        yield
        assert padroes() == antes
    finally:
        for modulo in modulos:
            subprocess.run(["pactl", "unload-module", modulo], check=False)


def test_captura_chega_a_cada_32_ms_e_some_ao_fechar():
    fonte = FontePipeWire(MICROFONE, exigir=True)
    assert len(fonte.ler()) == 512
    assert eco.origens("sputnik-escuta") == {MICROFONE}
    instantes = []
    for _ in range(60):
        fonte.ler()
        instantes.append(time.monotonic())
    assert np.diff(instantes[10:]).max() < 0.08
    fonte.fechar()
    time.sleep(0.2)
    assert not eco._existe("sputnik-escuta")


def test_alvo_que_nao_existe_nao_cai_em_outro_microfone():
    fonte = FontePipeWire("sputnik_nao_existe", exigir=True, espera_s=1)
    time.sleep(0.5)
    assert eco.origens("sputnik-escuta") == set()
    assert fonte.ler() is None
    fonte.fechar()


def test_eco_liga_no_microfone_e_na_saida_certos():
    cancelador = eco.CancelamentoDeEco(MICROFONE, CAIXA, exigir_saida=True)

    def rodar():
        assert cancelador.ligar()
        fonte = FontePipeWire(eco.FONTE, exigir=True)
        assert fonte.ler() is not None
        assert eco.origens("sputnik-escuta") == {eco.FONTE}
        assert eco.origens("sputnik_eco_microfone") == {MICROFONE}
        assert eco.origens("sputnik_eco_saida") == {CAIXA}
        fonte.fechar()

    try:
        rodar()
    finally:
        cancelador.desligar()
    time.sleep(0.3)
    assert not eco._existe(eco.FONTE)


def test_matar_a_saida_corta_o_som():
    saida = SaidaPipeWire(22050, CAIXA, exigir=True)
    audio = np.zeros(22050 * 20, np.int16)

    def escrever():
        try:
            saida.escrever(audio)
        except OSError:
            pass

    thread = threading.Thread(target=escrever)
    thread.start()
    time.sleep(0.5)
    assert eco._existe("sputnik-fala")
    inicio = time.monotonic()
    saida.matar()
    thread.join(1)
    assert time.monotonic() - inicio < 0.1 and not thread.is_alive()
