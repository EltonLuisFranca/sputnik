"""Escreve onde está o cursor: copia, manda o programa em uso colar e devolve o que estava copiado."""

from __future__ import annotations

import asyncio
import json
import re

from cerebro.contratos import ErroDeFerramenta

from .processos import rodar

_TERMINAIS = re.compile(r"ghostty|kitty|foot|alacritty|wezterm|konsole|terminal|xterm", re.I)
_IMAGENS = ("image/png", "image/jpeg")
_MAXIMO = 20_000_000


async def janela_ativa() -> tuple[str, bool]:
    """Endereço da janela em uso e se é um terminal."""
    saida = await rodar(["hyprctl", "activewindow", "-j"], limite_s=3)
    try:
        j = json.loads(saida.texto)
        endereco, classe = j["address"], j.get("class", "")
    except (ValueError, KeyError, TypeError):
        raise ErroDeFerramenta("Não há janela em uso para escrever.") from None
    if not re.fullmatch(r"0x[0-9a-f]+", endereco):      # vai dentro de um comando
        raise ErroDeFerramenta("Não há janela em uso para escrever.")
    return endereco, bool(_TERMINAIS.search(classe))


async def _atalho(modos: str, tecla: str, endereco: str) -> None:
    saida = await rodar(["hyprctl", "dispatch", f'hl.dsp.send_shortcut({{mods = "{modos}", key = "{tecla}", '
                                                f'window = "address:{endereco}"}})'], limite_s=3)
    if saida.codigo or saida.texto.strip() != "ok":
        raise ErroDeFerramenta("O programa em uso não aceitou o texto.")


async def _wl(*comando: str, entrada: bytes | None = None) -> bytes | None:
    """Em bytes, porque pode ser uma imagem. O wl-copy continua no fundo: não dá para esperar a saída dele."""
    saida = asyncio.subprocess.PIPE if entrada is None else asyncio.subprocess.DEVNULL
    processo = await asyncio.create_subprocess_exec(
        *comando, stdin=asyncio.subprocess.PIPE if entrada is not None else asyncio.subprocess.DEVNULL,
        stdout=saida, stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
    try:
        async with asyncio.timeout(5):
            lido, _ = await processo.communicate(entrada)
    except TimeoutError:
        processo.kill()
        return None
    return lido if processo.returncode == 0 else None


async def tipos_copiados() -> list[str]:
    return (await _wl("wl-paste", "--list-types") or b"").decode("utf-8", "replace").split()


async def ler_copiado() -> str | None:
    lido = await _wl("wl-paste", "--no-newline", "--type", "text")
    return None if lido is None else lido.decode("utf-8", "replace")


async def copiar(texto: str) -> None:
    await _wl("wl-copy", "--type", "text/plain;charset=utf-8", entrada=texto.encode())


async def guardar() -> tuple[str, bytes] | None:
    """O que está copiado agora, texto ou imagem, para devolver depois."""
    tipos = await tipos_copiados()
    tipo = next((t for t in _IMAGENS if t in tipos), "text" if tipos else None)
    lido = await _wl("wl-paste", "--no-newline", "--type", tipo) if tipo else None
    return (tipo, lido) if lido and len(lido) <= _MAXIMO else None


async def devolver(guardado: tuple[str, bytes] | None) -> None:
    if guardado:
        tipo, conteudo = guardado
        await _wl("wl-copy", "--type", "text/plain;charset=utf-8" if tipo == "text" else tipo, entrada=conteudo)


async def colar(texto: str) -> None:
    """Num terminal, quebra de linha executaria o que foi escrito: vira espaço."""
    endereco, terminal = await janela_ativa()
    if terminal:
        texto = re.sub(r"\s*\n\s*", " ", texto)
    await copiar(texto)
    await asyncio.sleep(0.06)
    await _atalho("CTRL + SHIFT" if terminal else "CTRL", "V", endereco)
    await asyncio.sleep(0.12)       # o programa busca o texto depois do atalho


async def desfazer() -> None:
    endereco, terminal = await janela_ativa()
    if not terminal:
        await _atalho("CTRL", "Z", endereco)
