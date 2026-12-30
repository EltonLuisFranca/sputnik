"""Os nomes que a pessoa pode dizer agora. A transcrição só acerta nome próprio que ela espera ouvir."""

from __future__ import annotations

import asyncio
import os
import re
import shutil

from cerebro.ferramentas import janelas
from cerebro.ferramentas.comum import visivel
from cerebro.ferramentas.processos import rodar
from cerebro.ferramentas.programas import junto, nome_do_programa, simples
from cerebro.ferramentas.projetos import Projeto, projetos

PROJETOS = 12       # os mexidos por último
CABEM = 320         # caracteres: a dica do Whisper aceita 224 tokens, e dela ele só guarda o fim
_INSTALADOS = {"claude": "Claude Code", "hyprctl": "Hyprland", "waybar": "Waybar", "docker": "Docker"}
_SEM_GRACA = {"sputnik", "api", "web", "app", "src", "site", "teste", "test", "backend", "frontend"}     # já está na dica, ou não ajuda
# Maiúscula no meio da frase: nome de gente, de programa, de empresa.
_PROPRIO = re.compile(r"(?<=[\w,;:] )[A-ZÀ-Ý][\w-]+(?: [A-ZÀ-Ý][\w-]+)*")


def _mexido(p: Projeto) -> float:
    quando = 0.0
    for arquivo in (p.pasta, p.pasta / ".git/index", p.pasta / ".git/logs/HEAD"):
        try:
            quando = max(quando, os.stat(arquivo).st_mtime)
        except OSError:
            pass
    return quando


def _dos_projetos() -> list[str]:
    recentes = sorted(projetos(), key=_mexido, reverse=True)[:PROJETOS]
    return [" ".join(re.split(r"[-_.\s]+", p.nome)).strip() for p in recentes]


async def _dos_programas() -> list[str]:
    # Só o nome do programa: o título diz o que a pessoa está vendo, e pode ter sido escrito por uma página.
    classes = dict.fromkeys(j.classe for j in await janelas.abertas() or [])
    return await asyncio.to_thread(lambda: [nome_do_programa(c) for c in classes])


async def _de_quem_toca() -> list[str]:
    saida = await rodar(["playerctl", "-p", "spotify", "metadata", "--format", "{{artist}}"], limite_s=2)
    return [] if saida.codigo else saida.texto.split(",")[:1]


def proprios(texto: str) -> list[str]:
    return [n for linha in texto.splitlines() for n in _PROPRIO.findall(linha.removeprefix("- "))]


def juntar(*listas: list[str]) -> list[str]:
    """Na ordem de importância, sem repetir, até onde cabe."""
    vistos: set[str] = set()
    certos, usado = [], 0
    for nome in (visivel(n).strip() for lista in listas for n in lista):
        chave = junto(simples(nome))
        if not 2 < len(chave) or len(nome) > 30 or len(nome.split()) > 4 or chave in vistos or chave in _SEM_GRACA or re.search(r"[.!?\"/\\⟨]", nome):
            continue
        if usado + len(nome) + 2 > CABEM:
            break
        vistos.add(chave)
        usado += len(nome) + 2
        certos.append(nome)
    return certos


async def do_momento(lembrancas: str = "") -> list[str]:
    async def tentar(coisa) -> list[str]:
        try:
            return await coisa
        except Exception:       # sem Hyprland, sem playerctl: a dica fica menor, e a voz segue
            return []

    programas, tocando, meus = await asyncio.gather(
        tentar(_dos_programas()), tentar(_de_quem_toca()), tentar(asyncio.to_thread(_dos_projetos)))
    fixos = [nome for comando, nome in _INSTALADOS.items() if shutil.which(comando)]
    return juntar(fixos, proprios(lembrancas), tocando, programas, meus)
