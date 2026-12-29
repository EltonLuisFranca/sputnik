"""O que fazer com cada bloco do microfone: onda, ativação, gravação da frase e interrupção.

Todo o tempo é contado em blocos de 32 ms, então o comportamento é o mesmo num teste que corre mais
rápido que o relógio. Nada aqui espera: a transcrição vai para `submeter`.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from collections.abc import Callable
from enum import Enum, auto

import numpy as np

from .ajustes import BLOCO, TAXA, Ajustes, blocos
from .detector import Trecho
from .onda import FAIXAS, Onda
from .texto_ouvido import CHAMOU, e_ordem, inventado, mais_parecida, tirar_nome
from .transcricao import Transcrito

log = logging.getLogger(__name__)

ANEL = blocos(2.0)            # tudo o que existe de áudio antes da ativação
ANTES_DA_ATIVACAO = blocos(1.5)
FOLGA = blocos(0.3)
ESPERA = blocos(5)            # ativou e ninguém falou
LIMITE = blocos(30)
SEM_FIM = blocos(24 * 3600)
REPETICAO = blocos(2)         # ignora novas ativações
ADIANTAR = FOLGA              # silêncio que já vale começar a transcrever
PARCIAL = blocos(2)           # cada parcial pode atrasar a transcrição final
ONDA_APAGA = blocos(0.3)
CAUDA_DA_FALA = blocos(0.25)  # resto de eco logo depois que o assistente para
ESPREITAS = (blocos(1.5), blocos(3))  # quando conferir se uma fala começou pelo nome
NAO_OUVIU = "Não ouvi o pedido. Pode repetir?"
NAO_ENTENDEU = "Não entendi. Pode repetir?"
FALOU_MESMO = blocos(0.4)     # numa conversa, menos que isso é um ruído, e não vale perguntar
SO_O_NOME = 4                 # blocos com voz depois da ativação que ainda são o fim do nome


class Fase(Enum):
    REPOUSO = auto()
    AGUARDANDO = auto()      # espera a pessoa começar a falar
    GRAVANDO = auto()
    SEGURANDO = auto()       # fala enquanto segura a tecla
    TRANSCREVENDO = auto()


class Escuta:
    def __init__(
        self,
        a: Ajustes,
        detector,
        ativador,
        avisar: Callable[..., None],                  # nome do método do ouvinte, argumentos
        submeter: Callable[[Callable[[], None]], None],
        transcrever: Callable[[np.ndarray], Transcrito],
        calar: Callable[[], None],
        dica: Callable[[], str] = lambda: "",
        parciais: Callable[[], bool] = lambda: False,
        espreitar: Callable[[], bool] = lambda: False,
    ) -> None:
        self._a, self._detector, self._ativador = a, detector, ativador
        self._avisar, self._submeter, self._transcrever = avisar, submeter, transcrever
        self._calar, self._dica, self._parciais = calar, dica, parciais
        self._pode_espreitar = espreitar
        self._trava = threading.RLock()
        self._interromper = blocos(a.interromper_s)
        self.por_voz = True      # falso na reserva: só a ativação ou um clique interrompem
        self._falando = False
        self._n = 0
        self._zerar()

    def _zerar(self) -> None:
        self._anel: deque[np.ndarray] = deque(maxlen=ANEL)
        self._trecho = Trecho(self._a.limiar_voz, self._a.limiar_silencio, self._a.fim_da_fala_s)
        self._onda = Onda()
        self._onda_acesa = self._percebeu = False
        self._surdo_ate = self._ativa_de_novo = 0
        self._janela_depois = 0.0
        self._recente_ate = 0                   # até quando uma ordem clara dispensa o nome
        self._ditado = False
        self._frase_nova = True                 # houve uma pausa: o que vier pode começar pelo nome
        self._repouso()

    def _repouso(self) -> None:
        self._fase = Fase.REPOUSO
        self._gravacao: list[np.ndarray] = []
        self._pedido: object | None = None      # transcrição que ainda interessa
        self._resultado: Transcrito | None = None
        self._ativou = False                    # o áudio inclui a palavra de ativação
        self._soltar_em = 0
        self._conversa = False      # janela depois de uma resposta
        self._chamado = False       # a pessoa chamou de propósito: se não der certo, ela precisa saber
        self._espreita: list[np.ndarray] | None = None      # começo de uma fala que talvez seja com ele
        self._conferindo = False

    # Comandos, vindos de outras threads

    @property
    def fase(self) -> Fase:
        return self._fase

    def parar(self) -> None:
        """A captura acabou (mudo ou dispositivo): esquece todo o áudio e o que estava em curso."""
        with self._trava:
            ocupada = self._fase is not Fase.REPOUSO
            if self._onda_acesa:
                self._avisar("onda", [0.0] * FAIXAS, False)
            if self._percebeu:
                self._avisar("percebeu", False)
            self._detector.zerar()
            self._ativador.zerar()
            self._zerar()
            if ocupada:
                self._avisar("desistiu")

    def falando(self, ligado: bool) -> None:
        with self._trava:
            self._falando = ligado
            if not ligado:
                self._surdo_ate = self._n + CAUDA_DA_FALA
                if self._janela_depois:
                    segundos, self._janela_depois = self._janela_depois, 0.0
                    self.janela(segundos)

    def janela(self, segundos: float, depois_da_fala: bool = False) -> None:
        with self._trava:
            if depois_da_fala or self._falando:
                self._janela_depois = segundos
            elif self._fase is Fase.REPOUSO or (
                self._fase is Fase.AGUARDANDO and not self._ativou
            ):
                self._repouso()
                if segundos > 0:
                    self._conversa = True
                    self._aguardar(blocos(segundos))
                    self._conversa_ate = self._prazo

    def ouvir(self, segundos: float) -> None:
        """Pedido por um clique: a próxima fala é com o assistente, sem precisar chamar."""
        with self._trava:
            self._janela_depois = 0.0
            self._calar()
            self._repouso()
            self._chamado = True
            self._ativou = True         # já avisa aqui, e não de novo quando a pessoa começar
            self._aguardar(blocos(segundos))
            self._avisar("ativou")

    def ditar(self, ligado: bool) -> None:
        """Toda fala vira frase, uma atrás da outra, até mandarem parar."""
        with self._trava:
            self._ditado, self._janela_depois = ligado, 0.0
            self._repouso()
            if ligado:
                self._calar()
                self._aguardar(SEM_FIM)

    def _seguir_ditado(self) -> None:
        piso = self._piso           # o que foi dito enquanto a frase anterior era transcrita ainda conta
        self._repouso()
        self._aguardar(SEM_FIM)
        self._piso = piso

    def segurar(self, ligado: bool) -> None:
        with self._trava:
            if ligado and self._fase is not Fase.SEGURANDO:
                self._janela_depois = 0.0
                self._calar()
                self._repouso()
                self._chamado = True
                self._fase = Fase.SEGURANDO
                self._gravar_desde(self._n - FOLGA)
                self._avisar("ativou")
            elif not ligado and self._fase is Fase.SEGURANDO and not self._soltar_em:
                self._soltar_em = self._n + max(1, FOLGA - self._trecho.silencio)

    # Áudio

    def bloco(self, x: np.ndarray) -> None:
        with self._trava:
            self._n += 1
            self._anel.append(x)
            amostras = x.astype(np.float32) / 32768
            p = self._detector.probabilidade(amostras)
            self._trecho.bloco(self._n, p)
            nota = self._ativador.nota(amostras)
            self._mostrar(amostras)
            if self._fase in (Fase.GRAVANDO, Fase.SEGURANDO):
                self._gravacao.append(x)
                self._com_voz += p >= self._a.limiar_voz
            if not self._ouvir_nome(nota):
                self._espreitar(x)
                self._andar()

    def _mostrar(self, amostras: np.ndarray) -> None:
        t = self._trecho
        # A voz do próprio assistente não acende a onda.
        alheia = self._falando or self._n < self._surdo_ate
        ouvindo = self._fase in (Fase.GRAVANDO, Fase.SEGURANDO)
        voz = t.ativo and t.silencio < ONDA_APAGA and (ouvindo or not alheia)
        valores = self._onda.quadro(amostras, voz)
        if voz:
            self._avisar("onda", valores, True)
        elif self._onda_acesa:
            self._avisar("onda", [0.0] * FAIXAS, False)
        self._onda_acesa = voz
        percebeu = t.ativo and (ouvindo or not alheia)
        if percebeu != self._percebeu:
            self._percebeu = percebeu
            self._avisar("percebeu", percebeu)

    def _ouvir_nome(self, nota: float) -> bool:
        a = self._a
        reserva = self._falando and not self.por_voz
        limiar = a.limiar_ativacao_falando if reserva else a.limiar_ativacao
        if nota < limiar or self._n < self._ativa_de_novo or self._ditado:
            return False
        if self._fase not in (Fase.REPOUSO, Fase.AGUARDANDO):
            return False
        if self._falando:
            self._calar()
            self._avisar("interrompido")
        self._ativa_de_novo = self._n + REPETICAO
        self._janela_depois = 0.0
        self._repouso()
        self._chamado = self._ativou = True
        self._fase = Fase.GRAVANDO
        # Leva junto a palavra de ativação: o texto sai melhor inteiro, e o nome é tirado depois.
        inicio = self._trecho.inicio if self._trecho.ativo else self._n
        self._gravar_desde(max(inicio - FOLGA, self._n - ANTES_DA_ATIVACAO))
        self._avisar("ativou")
        return True

    def _espreitar(self, x: np.ndarray) -> None:
        """Ouve o começo de cada fala só para saber se é com o assistente. Nada disso é mostrado,
        registrado nem guardado: sem o nome, o áudio e o texto somem aqui."""
        t = self._trecho
        if not t.ativo or t.silencio >= ADIANTAR:
            self._frase_nova = True
        if self._fase is not Fase.REPOUSO or self._falando or self._n < self._surdo_ate:
            self._espreita = None
            return
        if self._espreita is None:
            # Vale a cada pausa, e não só no começo: com um vídeo tocando, a fala nunca "acaba".
            if not (self._frase_nova and t.ativo and t.seguidos >= 2 and self._pode_espreitar()):
                return
            self._frase_nova = False
            quantos = min(len(self._anel), t.seguidos + FOLGA)
            self._espreita = list(self._anel)[len(self._anel) - quantos:]
            self._espreitas = 0
        else:
            self._espreita.append(x)
        if self._conferindo:
            return
        acabou = not t.ativo or t.silencio >= ADIANTAR
        if acabou or len(self._espreita) >= ESPREITAS[self._espreitas]:
            self._espreitas += 1
            self._conferir(self._espreita, acabou or self._espreitas == len(ESPREITAS))

    def _conferir(self, espreita: list[np.ndarray], ultima: bool) -> None:
        self._conferindo = True
        audio = np.concatenate(espreita)

        def trabalho() -> None:
            try:
                r = self._transcrever(audio)
            except Exception:
                log.exception("a transcrição falhou")
                r = Transcrito("", -10.0)
            with self._trava:
                self._conferindo = False
                if self._espreita is not espreita:
                    return              # algo mais importante começou, ou desligaram o microfone
                a = self._a
                semelhanca, palavra = mais_parecida(r.texto, a.nomes)
                achou = semelhanca >= CHAMOU and not inventado(
                    r.texto, r.confianca, a.confianca_minima - 0.3, self._dica())
                ordem = not achou and self._n < self._recente_ate and r.confianca > -0.6 and e_ordem(r.texto)
                # Para acertar o reconhecimento. Da fala, só a palavra quase igual ao nome.
                log.info("procurei o nome em %.1f s de fala: %s (%.2f%s), confiança %.2f",
                         len(audio) / TAXA, "achei" if achou else "é uma ordem" if ordem else "não achei", semelhanca,
                         f' "{palavra}"' if semelhanca >= 0.6 else "", r.confianca)
                if r.texto.strip():
                    self._avisar("ouviu", r.texto.strip(), achou or ordem)
                if achou or ordem:
                    self._repouso()
                    self._chamado = self._ativou = achou
                    self._fase = Fase.GRAVANDO
                    self._gravacao = espreita
                    self._com_voz = SO_O_NOME   # se foi só o nome, o texto inteiro vai dizer
                    self._ultima_parcial = self._piso = self._n
                    self._ativa_de_novo = self._n + REPETICAO
                    self._avisar("ativou")
                elif ultima:
                    self._espreita = None

        self._submeter(trabalho)

    def _andar(self) -> None:
        t, fase = self._trecho, self._fase
        if fase is Fase.REPOUSO:
            if self._falando and self.por_voz and t.ativo and t.seguidos >= self._interromper:
                self._calar()
                self._janela_depois = 0.0
                self._fase = Fase.GRAVANDO
                self._gravar_desde(max(t.inicio - FOLGA, self._n - blocos(1)))
                self._avisar("interrompido")
        elif fase is Fase.AGUARDANDO:
            if t.ativo and t.seguidos >= 2 and self._n >= self._surdo_ate:
                self._fase = Fase.GRAVANDO
                self._gravar_desde(max(t.inicio - FOLGA, self._piso))
                if not self._ativou and not self._ditado:
                    self._avisar("ativou")
                # O nome já ficou para trás. Se vier de novo, sai pelo começo do texto.
                self._ativou = False
            elif self._n >= self._prazo:
                self._desistir()
        elif fase is Fase.GRAVANDO:
            if len(self._gravacao) >= LIMITE:
                self._fechar()
            elif t.silencio == 0:
                self._pedido = None  # voltou a falar: a transcrição adiantada não serve mais
                self._talvez_parcial()
            elif not t.ativo:
                self._fechar()
            elif t.silencio >= ADIANTAR and self._pedido is None and not self._so_o_nome():
                self._pedir()
        elif fase is Fase.SEGURANDO:
            if len(self._gravacao) >= LIMITE or (self._soltar_em and self._n >= self._soltar_em):
                self._fechar()
            else:
                self._talvez_parcial()

    def _aguardar(self, prazo: int) -> None:
        self._fase = Fase.AGUARDANDO
        self._prazo = self._n + prazo
        self._piso = self._n

    def _gravar_desde(self, numero: int) -> None:
        """Começa a gravação com o que ainda está no buffer circular a partir do bloco `numero`."""
        quantos = min(len(self._anel), max(0, self._n - numero + 1))
        self._gravacao = list(self._anel)[len(self._anel) - quantos:]
        self._com_voz = 0 if self._ativou else min(self._trecho.seguidos, quantos)
        self._ultima_parcial = self._n
        self._piso = self._n

    def _so_o_nome(self) -> bool:
        return self._ativou and self._com_voz < SO_O_NOME

    def _fechar(self) -> None:
        if self._so_o_nome():
            self._aguardar(ESPERA)
        elif self._com_voz < 2:
            self._desistir()
        else:
            self._fase = Fase.TRANSCREVENDO
            self._piso = self._n
            if self._pedido is None:
                self._pedir()
            elif self._resultado is not None:
                self._concluir(self._resultado)

    def _desistir(self, motivo: str = NAO_OUVIU) -> None:
        if self._ditado:
            self._seguir_ditado()
            return
        motivo = (motivo,) if self._chamado else ()
        if self._conversa and not motivo and self._n < self._conversa_ate:
            # Foi só um ruído: não pode custar o resto do tempo que a pessoa tinha para continuar.
            ate = self._conversa_ate
            self._repouso()
            self._conversa = True
            self._aguardar(ate - self._n)
            self._avisar("continua", self._a_segundos(ate - self._n))
            return
        self._repouso()
        self._avisar("desistiu", *motivo)

    @staticmethod
    def _a_segundos(n: int) -> float:
        return n * BLOCO / TAXA

    # Transcrição

    def _audio(self) -> np.ndarray:
        sobra = max(0, self._trecho.silencio - FOLGA)
        return np.concatenate(self._gravacao[: len(self._gravacao) - sobra] or self._gravacao)

    def _pedir(self) -> None:
        pedido = self._pedido = object()
        self._resultado = None
        audio = self._audio()

        def trabalho() -> None:
            if self._pedido is not pedido:
                return
            try:
                resultado = self._transcrever(audio)
            except Exception:
                log.exception("a transcrição falhou")
                resultado = Transcrito("", -10.0)
            with self._trava:
                if self._pedido is pedido:
                    self._resultado = resultado
                    if self._fase is Fase.TRANSCREVENDO:
                        self._concluir(resultado)

        self._submeter(trabalho)

    def _concluir(self, r: Transcrito) -> None:
        if self._ditado:
            vale = not inventado(r.texto, r.confianca, self._a.confianca_minima, self._dica())
            self._seguir_ditado()
            if vale:
                self._avisar("frase", r.texto.strip())
            return
        if inventado(r.texto, r.confianca, self._a.confianca_minima, self._dica()):
            log.info("fala descartada, confiança %.2f", r.confianca)     # nunca o texto
            self._chamado |= self._conversa and self._com_voz >= FALOU_MESMO
            self._desistir(NAO_ENTENDEU)
            return
        texto = tirar_nome(r.texto, self._a.nomes, self._ativou)
        if texto:
            self._repouso()
            self._recente_ate = self._n + blocos(max(0.1, self._a.ordens_sem_nome_s))
            self._avisar("frase", texto)
        else:
            # Disse só o nome. O que veio enquanto transcrevia ainda conta.
            piso = self._piso
            self._aguardar(ESPERA)
            self._piso = piso

    def _talvez_parcial(self) -> None:
        if (self._n - self._ultima_parcial < PARCIAL or self._com_voz < SO_O_NOME
                or not self._parciais()):
            return
        self._ultima_parcial = self._n + LIMITE  # uma de cada vez
        gravacao, audio = self._gravacao, self._audio()

        def trabalho() -> None:
            try:
                r = self._transcrever(audio)
            except Exception:
                log.exception("a transcrição parcial falhou")
                return
            with self._trava:
                if self._gravacao is not gravacao:
                    return
                self._ultima_parcial = self._n
                if not inventado(r.texto, r.confianca, self._a.confianca_minima, self._dica()):
                    if texto := tirar_nome(r.texto, self._a.nomes, self._ativou):
                        self._avisar("parcial", texto)

        self._submeter(trabalho)
