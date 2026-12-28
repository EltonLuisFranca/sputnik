"""Guarda, remove ou testa a chave de acesso de um servidor MCP.

    python -m cerebro.conexoes.token guardar|remover|testar <nome>
"""

from __future__ import annotations

import asyncio
import getpass
import os
import sys
import tomllib
from pathlib import Path

from cerebro.conexoes import cofre
from cerebro.conexoes.mcp_cliente import ServidorMCP
from cerebro.contratos import ErroDeFerramenta


def _config(nome: str) -> dict:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    arquivo = base / "sputnik" / "config.toml"
    try:
        secao = tomllib.loads(arquivo.read_text()).get("mcp", {}).get(nome)
    except (OSError, tomllib.TOMLDecodeError) as erro:
        raise ErroDeFerramenta(f"Não consegui ler {arquivo}: {erro}") from None
    if not secao or not secao.get("url"):
        raise ErroDeFerramenta(f"Falta a seção [mcp.{nome}] com url em {arquivo}.")
    return secao


async def _testar(nome: str) -> str:
    servidor = ServidorMCP(nome, _config(nome))
    try:
        await servidor.atualizar(forcar=True)
        return f"Conectou. O servidor tem {len(servidor.acoes)} ações."
    finally:
        await servidor.fechar()


def main(argumentos: list[str]) -> int:
    if len(argumentos) != 2 or argumentos[0] not in ("guardar", "remover", "testar"):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    acao, nome = argumentos
    if not cofre.NOME_VALIDO.fullmatch(nome):
        print("Nome inválido: use letras, números, - e _.", file=sys.stderr)
        return 2
    try:
        if acao == "guardar":
            if not sys.stdin.isatty():  # sem terminal o getpass mostraria o que foi digitado
                print("Rode num terminal, para digitar a chave sem ela aparecer.", file=sys.stderr)
                return 2
            chave = getpass.getpass("Chave de acesso (não aparece): ").strip()
            if not chave or not chave.isascii() or not chave.isprintable():
                print("Chave vazia ou com caracteres estranhos. Nada foi guardado.", file=sys.stderr)
                return 1
            print("Guardada", asyncio.run(cofre.guardar(nome, chave)) + ".")
        elif acao == "remover":
            asyncio.run(cofre.remover(nome))
            print("Removida.")
        else:
            print(asyncio.run(_testar(nome)))
    except ErroDeFerramenta as erro:
        print(erro, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
