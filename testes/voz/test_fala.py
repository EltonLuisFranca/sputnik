import threading
import time

import numpy as np

from cerebro.voz.fala import Fala


class VozFalsa:
    taxa = 1000

    def __init__(self):
        self.frases = []

    def sintetizar(self, frase):
        self.frases.append(frase)
        yield np.ones(100, np.int16)


class SaidaFalsa:
    """Demora a tocar, e `matar` solta quem estiver esperando, como o processo de verdade."""

    def __init__(self, taxa):
        self.tocado, self.morta = 0, threading.Event()

    def escrever(self, audio):
        if self.morta.wait(0.02):
            raise BrokenPipeError
        self.tocado += len(audio)

    def terminar(self):
        self.morta.wait(0.05)

    def matar(self):
        self.morta.set()


def montar():
    voz, avisos, saidas = VozFalsa(), [], []

    def abrir(taxa):
        saidas.append(SaidaFalsa(taxa))
        return saidas[-1]

    return Fala(voz, abrir, avisos.append), voz, avisos, saidas


def esperar(condicao, limite=2):
    fim = time.monotonic() + limite
    while not condicao():
        assert time.monotonic() < fim, "demorou demais"
        time.sleep(0.002)


def test_fala_em_ordem_num_fluxo_so():
    fala, voz, avisos, saidas = montar()
    fala.dizer("Um. Dois. Três.")
    esperar(lambda: avisos == [True, False])
    assert voz.frases == ["Um.", "Dois.", "Três."] and len(saidas) == 1
    assert not fala.ocupada
    fala.encerrar()


def test_calar_corta_na_hora_e_esvazia_a_fila():
    fala, voz, avisos, saidas = montar()
    fala.dizer("Uma frase. " * 50)
    esperar(lambda: avisos == [True])
    inicio = time.monotonic()
    fala.calar()
    esperar(lambda: avisos == [True, False])
    assert time.monotonic() - inicio < 0.1
    assert len(voz.frases) < 10 and saidas[0].morta.is_set()
    fala.dizer("De novo.")
    esperar(lambda: avisos == [True, False, True, False])
    assert voz.frases[-1] == "De novo."
    fala.encerrar()


def test_erro_na_voz_nao_derruba_a_fala():
    fala, voz, avisos, _ = montar()
    original, voz.sintetizar = voz.sintetizar, lambda _: 1 / 0
    fala.dizer("Quebra.")
    esperar(lambda: avisos == [False])
    voz.sintetizar = original
    fala.dizer("Volta.")
    esperar(lambda: avisos == [False, True, False])
    fala.encerrar()
