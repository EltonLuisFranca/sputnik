"""O que a pessoa vê e ouve como resposta. Uma de cada vez: a próxima espera a atual terminar."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Callable, Iterable

from cerebro.contratos import Fonte, Voz
from cerebro.nucleo.fala import Frases

FONTES_MOSTRADAS = 6


class Resposta:
    def __init__(self, saida: "Saida", id_: str, por_voz: bool):
        self.id = id_
        self.texto = ""
        self.pronta = False
        self.fontes: tuple[Fonte, ...] = ()
        self.discreta = False       # falada, mas sem abrir o painel: o card já mostrou o efeito
        self._saida = saida
        self._falar = por_voz
        self._frases = Frases()
        self._faladas = 0
        self._mostrado = 0

    def acrescentar(self, texto: str) -> None:
        if texto and not self.pronta:
            self.texto += texto
            self._saida.andar(self)

    def separar(self) -> None:
        """Depois de usar ferramentas, a continuação vai em outro parágrafo."""
        if self.texto and not self.texto.endswith("\n"):
            self.texto += "\n\n"

    def narrar(self, frase: str) -> None:
        """Conta o que está fazendo, no meio do trabalho. Não gasta as frases da resposta. Se ainda está dizendo
        a anterior, só escreve: falar tudo deixaria a voz atrasada em relação ao que acontece."""
        falar = self._falar and not self._saida.dizendo
        self.separar()
        guardado, self._falar = self._falar, False
        self.acrescentar(frase)
        self._falar = guardado
        if falar and self._saida.atual is self:
            self._saida.dizer(frase)

    def so_no_card(self, texto: str) -> None:
        """Detalhe que não é falado."""
        self.falar_o_resto()
        self._falar = False
        self.separar()
        self.acrescentar(texto)

    def falar_o_resto(self) -> None:
        self._saida.andar(self, fim=True)

    def terminar(self, fontes: Iterable[Fonte] = ()) -> None:
        if not self.pronta:
            self.fontes = tuple(fontes)[:FONTES_MOSTRADAS]
            self.pronta = True
            self._saida.andar(self, fim=True)


class Saida:
    def __init__(self, transmitir: Callable[[dict], None], *, frases_faladas: int,
                 ao_mudar: Callable[[], None]):
        self._transmitir = transmitir
        self._limite_frases = frases_faladas
        self._ao_mudar = ao_mudar
        self.so_voz = False                     # ninguém está lendo: fala a resposta inteira
        self._espera: deque[Resposta] = deque()
        self._numero = 0
        # Ids nunca se repetem entre reinícios: o card não pode emendar uma resposta em outra.
        self._prefixo = f"r{int(time.time() * 1000):x}"
        self.atual: Resposta | None = None      # a última mostrada, pronta ou não
        self.fim = 0.0                          # quando a última terminou
        self.voz: Voz | None = None
        self._falas: asyncio.Queue[str] = asyncio.Queue()
        self.dizendo = False                    # há frase entregue e ainda não ouvida até o fim

    def nova(self, por_voz: bool) -> Resposta:
        self._numero += 1
        return Resposta(self, f"{self._prefixo}-{self._numero}", por_voz)

    @property
    def em_curso(self) -> bool:
        return bool(self.atual and not self.atual.pronta)

    def andar(self, r: Resposta, fim: bool = False) -> None:
        if r is not self.atual:
            if self.em_curso:
                if r not in self._espera:
                    self._espera.append(r)
                return
            if not r.texto:
                return
            self.atual = r
        novo = r.texto[r._mostrado:]
        if novo:
            r._mostrado = len(r.texto)
            self._transmitir({"t": "texto", "id": r.id, "acrescenta": novo})
            self._ao_mudar()
        if r._falar:
            for frase in r._frases.alimentar(novo) + (r._frases.terminar() if fim or r.pronta else []):
                self._dizer(r, frase)
        if r.pronta:
            self._transmitir(self._fim(r))
            self.fim = time.monotonic()
            self._ao_mudar()
            if self._espera:
                self.andar(self._espera.popleft(), fim=False)

    @staticmethod
    def _fim(r: Resposta) -> dict:
        return {"t": "texto_fim", "id": r.id, "fontes": [{"titulo": f.titulo, "url": f.url} for f in r.fontes]}

    def _dizer(self, r: Resposta, frase: str) -> None:
        if self.voz and (self.so_voz or r._faladas < self._limite_frases):
            r._faladas += 1
            self.dizer(frase)

    def dizer(self, frase: str) -> None:
        if self.voz:
            self.dizendo = True
            self._falas.put_nowait(frase)

    async def falar(self) -> None:
        """Entrega as frases à voz, em ordem, sem prender quem gera o texto."""
        while True:
            frase = await self._falas.get()
            if self.voz:
                try:
                    await self.voz.dizer(frase)
                except Exception:
                    self.dizendo = False

    async def calar(self) -> None:
        while not self._falas.empty():
            self._falas.get_nowait()
        if self.atual:
            self.atual._falar = False
        for r in self._espera:
            r._falar = False
        self.dizendo = False
        if self.voz:
            await self.voz.calar()

    def mensagens(self) -> list[dict]:
        """A resposta atual inteira, para um card que acabou de chegar."""
        r = self.atual
        if not r:
            return []
        texto = {"t": "texto", "id": r.id, "acrescenta": r.texto[:r._mostrado]}
        return [texto, self._fim(r)] if r.pronta else [texto]
