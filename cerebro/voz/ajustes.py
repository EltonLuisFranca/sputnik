"""Ajustes da seção [voz] da configuração. Tudo tem padrão: o dicionário pode vir vazio."""

from __future__ import annotations

import logging
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from .baixar import pasta_dados, pasta_modelos

log = logging.getLogger(__name__)

TAXA = 16_000
BLOCO = 512  # 32 ms


def blocos(segundos: float) -> int:
    return max(1, round(segundos * TAXA / BLOCO))


@dataclass(frozen=True)
class Ajustes:
    # Som. Vazio = o padrão do sistema. Aceita o nome do nó (veja `wpctl status -n`).
    microfone: str = ""
    saida: str = ""
    eco: bool = True      # cancelamento de eco do PipeWire
    fone: bool = False    # com fone, dispensa o cancelamento e deixa interromper falando

    # Palavra de ativação: nome em modelos/ (sem .onnx) ou caminho completo.
    modelo_ativacao: str = "hey_jarvis"
    limiar_ativacao: float = 0.5
    limiar_ativacao_falando: float = 0.8  # só na reserva, sem cancelamento de eco
    nomes: tuple[str, ...] = ("sputnik", "jarvis")  # tirados do começo da frase
    # Transcreve o começo de cada fala, na própria máquina, e só segue se ouvir um dos nomes. O resto
    # é descartado. Só com a transcrição na placa, que é rápida o bastante.
    chamar_pelo_texto: bool = True
    # Por este tempo depois de um pedido, uma fala que começa por uma ordem clara ("abre...",
    # "fecha...") vale sem o nome. 0 desliga.
    ordens_sem_nome_s: float = 180

    # Detector de voz.
    limiar_voz: float = 0.5
    limiar_silencio: float = 0.35
    fim_da_fala_s: float = 0.7
    interromper_s: float = 0.25

    # Transcrição: auto, whisper.cpp ou faster-whisper.
    transcricao: str = "auto"
    modelo_placa: str = "ggml-large-v3-turbo-q5_0.bin"
    modelo_cpu: str = "faster-whisper-small"
    servidor_whisper: str = ""  # vazio = <dados>/bin/whisper-server
    palavras: tuple[str, ...] = ("Spotify", "Claude", "Google Chrome", "VS Code", "Downloads")
    confianca_minima: float = -0.9
    parciais: bool = True  # só com o whisper.cpp, que é rápido o bastante

    # Fala.
    falar: bool = True
    voz: str = "pt_BR-faber-medium"
    ritmo: float = 1.0  # maior = mais devagar

    @classmethod
    def de(cls, config: dict[str, Any]) -> Ajustes:
        conhecidos = {c.name for c in fields(cls)}
        # `ativa` e `janela_s` são do núcleo, na mesma seção.
        if sobra := config.keys() - conhecidos - {"ativa", "janela_s"}:
            log.warning("ajustes de voz desconhecidos: %s", ", ".join(sorted(sobra)))
        return cls(**{
            k: tuple(v) if isinstance(v, list) else v for k, v in config.items() if k in conhecidos
        })

    def modelo(self, nome: str, extensao: str = "") -> Path:
        caminho = Path(nome).expanduser()
        return caminho if caminho.is_absolute() else pasta_modelos() / f"{nome}{extensao}"

    @property
    def programa_whisper(self) -> Path:
        if self.servidor_whisper:
            return Path(self.servidor_whisper).expanduser()
        return pasta_dados() / "bin" / "whisper-server"
