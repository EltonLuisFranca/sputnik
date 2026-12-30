"""Liga captura, escuta, transcrição e fala, e cumpre o contrato `Voz`.

Três threads próprias: a que lê o microfone (nunca espera por nada), a da transcrição e a da fala.
O núcleo só recebe avisos no laço asyncio dele.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from cerebro.contratos import OuvinteVoz

from .ajustes import Ajustes
from .ativacao import Ativador
from .captura import Fonte, FontePipeWire
from .detector import DetectorDeVoz
from .eco import FONTE, CancelamentoDeEco
from .escuta import Escuta
from .fala import Fala, Saida, SaidaPipeWire, Sintetizador, VozPiper
from .transcricao import FasterWhisper, Transcrito, Transcritor, criar_transcritor

log = logging.getLogger(__name__)

SEM_MODELOS = "Faltam os modelos de voz. Rode: python -m cerebro.voz.baixar"
SEM_MICROFONE = "Microfone indisponível"


class VozLocal:
    """As peças podem ser trocadas nos testes: fonte de áudio, transcritor, voz e saída."""

    def __init__(
        self,
        ajustes: Ajustes,
        *,
        abrir_fonte: Callable[[], Fonte] | None = None,
        criar_transcritor: Callable[[Ajustes], Transcritor] = criar_transcritor,
        criar_voz: Callable[[], Sintetizador] | None = None,
        abrir_saida: Callable[[int], Saida] | None = None,
    ) -> None:
        self._a = a = ajustes
        self._abrir_fonte = abrir_fonte or self._abrir_microfone
        self._criar_transcritor = criar_transcritor
        self._criar_voz = criar_voz or (lambda: VozPiper(a.modelo(a.voz, ".onnx"), a.ritmo))
        self._abrir_saida = abrir_saida or (lambda taxa: SaidaPipeWire(taxa, a.saida))
        self._usar_eco = abrir_fonte is None and a.eco and not a.fone
        self._eco = CancelamentoDeEco(a.microfone, a.saida)
        self._laco: asyncio.AbstractEventLoop | None = None
        self._ouvinte: OuvinteVoz | None = None
        self._escuta: Escuta | None = None
        self._fala: Fala | None = None
        self._transcritor: Transcritor | None = None
        self._nomes: list[str] = []
        self._pesado = ThreadPoolExecutor(1, thread_name_prefix="sputnik-transcricao")
        self._troca = asyncio.Lock()
        self._captando: threading.Thread | None = None
        self._parar = threading.Event()
        self._fonte: Fonte | None = None
        self._trava_fonte = threading.Lock()
        self._mudo = False
        self._disponivel: tuple[bool, str] | None = None
        self._falando = False

    # Contrato

    async def iniciar(self, ouvinte: OuvinteVoz) -> None:
        self._laco, self._ouvinte = asyncio.get_running_loop(), ouvinte
        if self._a.falar:
            try:
                voz = await asyncio.to_thread(self._criar_voz)
                self._fala = Fala(voz, self._abrir_saida, self._ao_falar)
            except Exception as erro:
                log.error("sem voz para falar: %s", erro)
        try:
            detector, ativador = await asyncio.to_thread(
                lambda: (DetectorDeVoz(self._a.modelo("silero_vad", ".onnx")),
                         Ativador(self._a.modelo(self._a.modelo_ativacao, ".onnx")))
            )
        except Exception as erro:
            log.error("a escuta não abriu: %s", erro)
            self._avisar("microfone", False, SEM_MODELOS)
            return
        self._escuta = Escuta(
            self._a, detector, ativador, self._avisar, self._pesado.submit, self._transcrever,
            self._calar,
            parciais=lambda: bool(
                self._a.parciais and self._transcritor and self._transcritor.rapido
            ),
            espreitar=lambda: bool(
                self._a.chamar_pelo_texto and self._transcritor and self._transcritor.rapido
            ),
        )
        # Carrega em segundo plano: a onda e a ativação já funcionam, e a primeira frase espera.
        self._pesado.submit(self._carregar_transcritor)
        async with self._troca:
            if not self._mudo:
                self._ligar_captura()

    async def encerrar(self) -> None:
        async with self._troca:
            await self._desligar_captura()
        if self._fala:
            await asyncio.to_thread(self._fala.encerrar)
        if self._transcritor:
            await asyncio.to_thread(self._transcritor.encerrar)
        self._pesado.shutdown(wait=False, cancel_futures=True)

    async def mudo(self, ligado: bool) -> None:
        async with self._troca:
            if ligado == self._mudo:
                return
            self._mudo = ligado
            if ligado:
                await self._desligar_captura()
            elif self._escuta:
                self._ligar_captura()

    async def falar_segurando(self, ligado: bool) -> None:
        if self._ouvindo:
            self._escuta.segurar(ligado)
        elif ligado:
            self._avisar("desistiu")

    async def _espera_microfone(self) -> bool:
        for _ in range(60):             # pode estar acabando de abrir
            if self._ouvindo:
                return True
            await asyncio.sleep(0.05)
        return False

    async def ouvir(self, segundos: float) -> None:
        if await self._espera_microfone():
            self._escuta.ouvir(segundos)
        else:
            self._avisar("desistiu")

    async def ditar(self, ligado: bool) -> bool:
        if ligado and not await self._espera_microfone():
            return False
        if self._escuta:
            self._escuta.ditar(ligado)
        return True

    async def dizer(self, texto: str) -> None:
        if self._fala:
            self._fala.dizer(texto)

    async def calar(self) -> None:
        self._calar()

    async def abrir_janela(self, segundos: float) -> None:
        """Durante a fala, a contagem só começa quando ela terminar. Zero fecha a janela."""
        if self._ouvindo:
            self._escuta.janela(segundos, bool(self._fala and self._fala.ocupada))
        elif segundos > 0:
            self._avisar("desistiu")

    def esperar(self, nomes: list[str]) -> None:
        self._nomes = nomes
        if self._transcritor:
            self._transcritor.esperar(nomes)

    # Avisos

    def _avisar(self, nome: str, *argumentos) -> None:
        try:
            self._laco.call_soon_threadsafe(getattr(self._ouvinte, nome), *argumentos)
        except RuntimeError:  # o laço já fechou
            pass

    def _microfone(self, disponivel: bool, motivo: str = "") -> None:
        if self._disponivel != (disponivel, motivo):
            self._disponivel = (disponivel, motivo)
            self._avisar("microfone", disponivel, motivo)

    # Fala

    def _calar(self) -> None:
        if self._fala:
            self._fala.calar()

    def _ao_falar(self, ligado: bool) -> None:
        if self._escuta:
            self._escuta.falando(ligado)
        if ligado != self._falando:
            self._falando = ligado
            self._avisar("falando", ligado)

    # Transcrição, sempre na thread dela

    def _carregar_transcritor(self) -> None:
        reserva = self._a.modelo(self._a.modelo_cpu)
        tentativas = [lambda: self._criar_transcritor(self._a)]
        if reserva.is_dir():
            tentativas.append(lambda: FasterWhisper(reserva, self._a.palavras))
        for criar in tentativas:
            inicio = time.monotonic()
            try:
                transcritor = criar()
                transcritor.carregar()
            except Exception as erro:
                log.error("a transcrição não abriu: %s", erro)
                continue
            self._transcritor = transcritor
            transcritor.esperar(self._nomes)
            log.info("transcrição pronta em %.1f s (%s)", time.monotonic() - inicio,
                     type(transcritor).__name__)
            return

    def _transcrever(self, audio: np.ndarray) -> Transcrito:
        if self._transcritor is None:
            raise RuntimeError("sem transcrição: " + SEM_MODELOS)
        return self._transcritor.transcrever(audio)

    # Captura

    @property
    def _ouvindo(self) -> bool:
        return bool(self._escuta and self._captando and self._disponivel == (True, ""))

    def _ligar_captura(self) -> None:
        self._parar.clear()
        self._captando = threading.Thread(
            target=self._captar, name="sputnik-microfone", daemon=True
        )
        self._captando.start()

    async def _desligar_captura(self) -> None:
        self._parar.set()
        with self._trava_fonte:
            if self._fonte:
                self._fonte.fechar()
        if self._captando:
            await asyncio.to_thread(self._captando.join, 5)
            self._captando = None

    def _abrir_microfone(self) -> Fonte:
        com_eco = self._usar_eco and self._eco.ligar()
        self._escuta.por_voz = com_eco or self._a.fone
        if com_eco:
            return FontePipeWire(FONTE, exigir=True)
        return FontePipeWire(self._a.microfone, exigir=bool(self._a.microfone))

    def _captar(self) -> None:
        """Lê até mandarem parar. Se o dispositivo some, avisa e tenta de novo até ele voltar."""
        espera = 0.5
        try:
            while not self._parar.is_set():
                inicio, recebeu = time.monotonic(), False
                try:
                    fonte = self._abrir_fonte()
                    with self._trava_fonte:
                        self._fonte = fonte
                    while not self._parar.is_set() and (x := fonte.ler()) is not None:
                        if not recebeu:
                            recebeu, espera = True, 0.5
                            self._microfone(True)
                        self._escuta.bloco(x)
                except Exception:
                    log.exception("a captura falhou")
                finally:
                    with self._trava_fonte:
                        fonte, self._fonte = self._fonte, None
                    if fonte:
                        fonte.fechar()
                    self._escuta.parar()
                if self._parar.is_set():
                    break
                self._contar_falha_do_eco(recebeu and time.monotonic() - inicio > 10)
                self._microfone(False, SEM_MICROFONE)
                self._parar.wait(espera)
                espera = min(espera * 2, 5)
        finally:
            self._eco.desligar()
            self._disponivel = None

    def _contar_falha_do_eco(self, durou: bool) -> None:
        """Se só o caminho com eco falha, três vezes seguidas, passa ao microfone direto. Se o
        direto também falha, o problema é o dispositivo, e o cancelamento volta a ser tentado."""
        direto = self._eco.falhas >= 3
        self._eco.falhas = 0 if durou or direto else self._eco.falhas + 1
