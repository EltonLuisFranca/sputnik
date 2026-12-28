"""Tokens dos servidores: cofre do sistema (libsecret) ou, na falta dele, arquivo 0600.

O token só passa por entrada e saída padrão do `secret-tool`, nunca por argumento de processo, que
qualquer programa do usuário consegue ver.
"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

NOME_VALIDO = re.compile(r"[a-z0-9][a-z0-9_-]{0,40}", re.IGNORECASE)


def _arquivo(nome: str) -> Path:
    if not NOME_VALIDO.fullmatch(nome):
        raise ValueError("nome de servidor inválido: use letras, números, - e _")
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "sputnik" / "tokens" / nome


async def _secret_tool(*args: str, entrada: bytes | None = None) -> tuple[bool, str]:
    """(funcionou, saída). O cofre trancado abre uma janela do sistema: daí o prazo longo."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "secret-tool", *args,
            stdin=asyncio.subprocess.PIPE if entrada is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return False, ""
    try:
        saida, _ = await asyncio.wait_for(proc.communicate(entrada), 60)
    except TimeoutError:
        return False, ""
    finally:
        if proc.returncode is None:
            proc.kill()
    return proc.returncode == 0, saida.decode(errors="replace")


async def ler(nome: str) -> str:
    """Token guardado, ou vazio."""
    arquivo = _arquivo(nome)
    ok, saida = await _secret_tool("lookup", "servico", "sputnik-mcp", "nome", nome)
    if ok and saida.strip():
        return saida.strip()
    try:
        return arquivo.read_text().strip()
    except OSError:
        return ""


async def guardar(nome: str, token: str) -> str:
    """Devolve onde guardou."""
    arquivo = _arquivo(nome)
    ok, _ = await _secret_tool(
        "store", f"--label=Sputnik: servidor {nome}", "servico", "sputnik-mcp", "nome", nome,
        entrada=token.encode(),
    )
    if ok:
        arquivo.unlink(missing_ok=True)
        return "no cofre de senhas do sistema"
    arquivo.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    arquivo.unlink(missing_ok=True)  # recria, para a permissão valer desde o primeiro byte
    with os.fdopen(os.open(arquivo, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(token)
    return f"em {arquivo}, porque o cofre do sistema não respondeu"


async def remover(nome: str) -> None:
    arquivo = _arquivo(nome)
    await _secret_tool("clear", "servico", "sputnik-mcp", "nome", nome)
    arquivo.unlink(missing_ok=True)
