"""O módulo inteiro, com modelos de verdade, áudio sintético e nenhum microfone ou alto-falante."""

import asyncio
import queue
import threading
import time

import numpy as np

from cerebro.voz.ajustes import Ajustes
from cerebro.voz.motor import VozLocal
from cerebro.voz.transcricao import Transcrito

from .conftest import Ouvinte, em_blocos, fala, juntar, precisa_modelos, silencio
from .test_fala import SaidaFalsa, VozFalsa

pytestmark = precisa_modelos


class FonteFalsa:
    """Entrega o que for posto na fila. Sem nada, entrega silêncio no ritmo de um microfone."""

    def __init__(self):
        self.fila, self.fechada = queue.Queue(), threading.Event()

    def tocar(self, x):
        for b in em_blocos(x):
            self.fila.put(b)

    def ler(self):
        if self.fechada.is_set():
            return None
        try:
            return self.fila.get(timeout=0.032)
        except queue.Empty:
            return np.zeros(512, np.int16)

    def fechar(self):
        self.fechada.set()


class TranscritorFalso:
    rapido, dica = False, ""

    def __init__(self, demora=0.0):
        self.audios, self.demora = [], demora

    def carregar(self):
        pass

    def esperar(self, nomes):
        self.nomes = nomes

    def transcrever(self, audio):
        time.sleep(self.demora)
        self.audios.append(audio)
        return Transcrito("Hey Jarvis, abre o navegador.", -0.2)

    def encerrar(self):
        pass


class Banca:
    def __init__(self, demora=0.0, falhas=0):
        self.fontes, self.falhas = [], falhas
        self.transcritor = TranscritorFalso(demora)
        self.ouvinte = Ouvinte()
        self.voz = VozLocal(
            Ajustes(), abrir_fonte=self._abrir, criar_transcritor=lambda _: self.transcritor,
            criar_voz=VozFalsa, abrir_saida=SaidaFalsa,
        )

    def _abrir(self):
        if self.falhas:
            self.falhas -= 1
            raise OSError("sem dispositivo")
        self.fontes.append(FonteFalsa())
        return self.fontes[-1]

    async def __aenter__(self):
        await self.voz.iniciar(self.ouvinte)
        await self.ate(lambda: (True, "") in self.ouvinte.de("microfone"))
        return self

    async def __aexit__(self, *_):
        await self.voz.encerrar()

    async def ate(self, condicao, limite=5):
        fim = time.monotonic() + limite
        while not condicao():
            assert time.monotonic() < fim, self.ouvinte.nomes()
            await asyncio.sleep(0.005)


async def test_frase_emendada_chega_inteira():
    async with Banca() as b:
        b.fontes[0].tocar(juntar(silencio(1.5), fala("emendada"), silencio(1.2)))
        await b.ate(lambda: b.ouvinte.de("frase"))
        assert b.ouvinte.nomes() == ["microfone", "ativou", "frase"]
        assert b.ouvinte.de("frase") == [("Abre o navegador.",)]
        # O áudio enviado cobre a fala inteira: 3 s, com as folgas.
        assert len(b.transcritor.audios[-1]) >= len(fala("emendada"))


async def test_sem_chamar_nada_acontece():
    async with Banca() as b:
        b.fontes[0].tocar(juntar(silencio(1), fala("sem_chamar"), silencio(1), fala("pergunta"),
                                 silencio(1)))
        await b.ate(lambda: b.fontes[0].fila.empty())
        await asyncio.sleep(0.1)
        assert b.ouvinte.nomes() == ["microfone"] and b.transcritor.audios == []


async def test_nome_pausa_e_pedido():
    async with Banca() as b:
        b.fontes[0].tocar(juntar(silencio(1.5), fala("ativacao"), silencio(2), fala("pergunta"),
                                 silencio(1)))
        await b.ate(lambda: b.ouvinte.de("frase"))
        assert b.ouvinte.nomes() == ["microfone", "ativou", "frase"]


async def test_leitura_segue_enquanto_transcreve():
    async with Banca(demora=1.0) as b:
        b.fontes[0].tocar(juntar(silencio(1.5), fala("emendada"), silencio(1), fala("pergunta"),
                                 silencio(1)))
        await b.ate(lambda: b.fontes[0].fila.empty())
        assert b.ouvinte.de("frase") == []
        await b.ate(lambda: b.ouvinte.de("frase"))


async def test_mudo_fecha_a_captura_e_volta():
    async with Banca() as b:
        await b.voz.mudo(True)
        assert b.fontes[0].fechada.is_set() and b.voz._captando is None
        assert not b.voz._escuta._anel
        await b.voz.falar_segurando(True)
        await asyncio.sleep(0.05)
        assert b.ouvinte.nomes() == ["microfone", "desistiu"] and len(b.fontes) == 1
        await b.voz.mudo(False)
        await b.ate(lambda: len(b.ouvinte.de("microfone")) == 2)
        assert len(b.fontes) == 2


async def test_dispositivo_some_e_volta():
    async with Banca() as b:
        b.falhas = 1
        b.fontes[0].fechar()
        await b.ate(lambda: len(b.ouvinte.de("microfone")) == 3)
        assert [d for d, _ in b.ouvinte.de("microfone")] == [True, False, True]


async def test_falar_por_cima_cala():
    async with Banca() as b:
        await b.voz.dizer("Uma resposta comprida. " * 200)
        await b.voz.abrir_janela(8)
        await b.ate(lambda: b.ouvinte.de("falando") == [(True,)])
        b.fontes[0].tocar(juntar(fala("pergunta"), silencio(1)))
        await b.ate(lambda: b.ouvinte.de("frase"))
        # A frase e o fim da fala vêm de threads diferentes: a ordem entre os dois não importa.
        assert b.ouvinte.nomes()[:3] == ["microfone", "falando", "interrompido"]
        assert "frase" in b.ouvinte.nomes()[3:]


async def test_janela_abre_quando_a_fala_termina():
    async with Banca() as b:
        await b.voz.dizer("Pronto.")
        await b.voz.abrir_janela(0.2)
        await b.ate(lambda: b.ouvinte.de("desistiu"))
        assert b.ouvinte.nomes() == ["microfone", "falando", "falando", "desistiu"]


async def test_nenhum_audio_em_disco(tmp_path, monkeypatch):
    """Nenhum arquivo é aberto para escrita da ativação até a frase."""
    import builtins
    import io
    import os

    escritos = []
    original, original_os = io.open, os.open

    def vigiar(arquivo, mode="r", *a, **k):
        if set(mode) & set("wax+"):
            escritos.append(arquivo)
        return original(arquivo, mode, *a, **k)

    def vigiar_os(caminho, flags, *a, **k):
        if flags & (os.O_WRONLY | os.O_RDWR):
            escritos.append(caminho)
        return original_os(caminho, flags, *a, **k)

    async with Banca() as b:
        monkeypatch.setattr(builtins, "open", vigiar)
        monkeypatch.setattr(io, "open", vigiar)
        monkeypatch.setattr(os, "open", vigiar_os)
        b.fontes[0].tocar(juntar(silencio(1.5), fala("emendada"), silencio(1.2)))
        await b.ate(lambda: b.ouvinte.de("frase"))
        monkeypatch.undo()
    assert escritos == []
