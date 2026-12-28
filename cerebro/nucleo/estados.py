"""Máquina de estados do card: várias situações ao mesmo tempo, só a mais importante aparece."""

from __future__ import annotations

from collections.abc import Callable

# Da mais para a menos importante (docs/01-produto.md).
PRIORIDADE = ("confirmar", "ouvindo", "erro", "respondendo", "pensando", "trabalhando", "percebeu")


class Estados:
    def __init__(self, ao_mudar: Callable[[dict], None]):
        self._ao_mudar = ao_mudar
        self._ativos: set[str] = set()
        self.mudo = False
        self.janela = False     # aceita continuação sem palavra de ativação
        self._ultima: dict | None = None

    @property
    def atual(self) -> str:
        return next((e for e in PRIORIDADE if e in self._ativos), "repouso")

    def mensagem(self) -> dict:
        return {"t": "estado", "estado": self.atual, "mudo": self.mudo, "janela": self.janela}

    def ativo(self, estado: str) -> bool:
        return estado in self._ativos

    def mudar(self, *, mudo: bool | None = None, janela: bool | None = None, **situacoes: bool) -> None:
        for estado, ligado in situacoes.items():
            if estado not in PRIORIDADE:
                raise ValueError(f"estado desconhecido: {estado}")
            (self._ativos.add if ligado else self._ativos.discard)(estado)
        if mudo is not None:
            self.mudo = mudo
        if janela is not None:
            self.janela = janela
        nova = self.mensagem()
        if nova != self._ultima:
            self._ultima = nova
            self._ao_mudar(nova)
