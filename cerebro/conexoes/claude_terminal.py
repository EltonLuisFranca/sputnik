"""Abre o Claude Code num terminal, na pasta do projeto e já com o pedido.

É o Claude da própria pessoa, com as configurações e permissões dela: ela acompanha e autoriza por lá.
O card só confirma, uma vez, o projeto e o texto que vai."""

from __future__ import annotations

import os
import pwd
import re
import shlex
import uuid
from pathlib import Path
from typing import Any

from cerebro.conexoes.claude_avisos import Avisos
from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco
from cerebro.ferramentas.acoes import _do_programa, _janela_nova, _lancar
from cerebro.ferramentas.janelas import abertas, achar_tela, focar, mover
from cerebro.ferramentas.programas import Programa, junto, programa_de_terminal, simples
from cerebro.ferramentas.projetos import achar_projeto

# O texto chega por um arquivo só da pessoa, apagado ao ser lido: não aparece na lista de processos nem depende
# de aspas, e o shell dela pode ser qualquer um.
_LER = 'texto=$(cat "$1"); rm -f "$1"; c=$2; shift 2; exec "$c" "$@" "$texto"'


def _e_o_claude(dito: str) -> bool:
    """O modelo às vezes põe o próprio Claude Code no lugar do projeto."""
    alvo = junto(simples(dito.rstrip("/").rsplit("/", 1)[-1]))
    programa = programa_de_terminal(dito.rsplit("/", 1)[-1]) if len(alvo) > 5 else None
    return alvo in ("claude", "cloud", "claudecode", "cloudcode") or bool(programa and programa.id == "claude")


def _pasta(args: dict[str, Any], validar: Any) -> Path | None:
    dito = str(args.get("projeto") or "").strip()
    if not dito or dito in ("~", "/") or simples(dito) in ("nenhum", "none", "null", "vazio") or _e_o_claude(dito):
        return None
    return validar(str(achar_projeto(dito)))


# "Pede para ele executar alguma coisa": não há o que entregar.
_VAGA = re.compile(r"^(?:(?:que ele|para ele|ele|a pessoa|por favor) )*(?:execut\w+|faz\w*|faca|rod\w+|realiz\w+|test\w+)?(?: ?(?:uma|alguma|qualquer|a|um|algum))*"
                   r" ?(?:tarefas?|coisas?|algo|comandos?|acao|testes?)?(?: qualquer)?[.!]?$")


def _tarefa(args: dict[str, Any]) -> str:
    texto = str(args.get("tarefa") or "").replace("\0", "").strip()
    if texto and _VAGA.match(simples(texto)):
        raise ErroDeFerramenta("Falta dizer o que o Claude deve fazer. Pergunte à pessoa: o que eu peço a ele, e em qual projeto?")
    # "/", "-" e "!" no começo seriam ordem para o programa, não pedido.
    return f"Tarefa: {texto}" if texto and not (texto[0].isalnum() or texto[0] in "\"'¿¡(") else texto


def _guardar(texto: str) -> Path:
    base = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "sputnik"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    arquivo = base / f"pedido-{uuid.uuid4().hex}"
    with os.fdopen(os.open(arquivo, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        f.write(texto)
    return arquivo


def ferramenta(executavel: Any, validar: Any, telas: dict[str, Any], avisos: Avisos) -> Ferramenta:
    """`executavel()` dá o caminho do claude; `validar(pasta)` recusa as que guardam segredos."""

    async def abrir(args: dict[str, Any], ctx: Contexto) -> Resultado:
        pasta, texto = _pasta(args, validar), _tarefa(args)
        tela = await achar_tela(str(args["tela"]), telas) if str(args.get("tela") or "").strip() else None
        shell = pwd.getpwuid(os.getuid()).pw_shell or "/bin/bash"
        claude, arquivo = executavel(), _guardar(texto) if texto else None
        pedido = avisos.novo(pasta.name if pasta else "pasta pessoal", texto) if texto else None
        comando = shlex.join(["sh", "-c", _LER, "sh", str(arquivo), claude, "--settings", avisos.ajustes(pedido)]) if arquivo else shlex.quote(claude)
        programa = Programa("claude", "Claude Code", (shell, "-ic", f"{comando}; exec {shlex.quote(shell)} -i"), True,
                            frozenset({"claude"}), frozenset())
        ctx.informar("Abrindo o Claude Code", None)
        antes = await abertas()
        try:
            await _lancar(_do_programa(programa).comando, "claude", pasta)
        except ErroDeFerramenta:
            if arquivo:
                arquivo.unlink(missing_ok=True)
            raise
        if antes is not None and (janela := await _janela_nova(antes, 6)):
            if tela:
                await mover(janela, tela)
            await focar(janela)
            if pedido:
                pedido.janela = janela.endereco
                avisos.guardar(pedido)
        onde = f"no projeto {pasta.name}" if pasta else "na pasta pessoal, porque não foi dito um projeto"
        if not texto:
            return Resultado(f"Abri o Claude Code num terminal, {onde}, sem pedido nenhum.")
        return Resultado(f"Abri o Claude Code num terminal, {onde}, e entreguei o pedido. Ele vai trabalhar lá; ainda não "
                         "terminou nada. As autorizações aparecem no terminal, e você avisa quando ele terminar.")

    def descrever(args: dict[str, Any]) -> tuple[str, str]:
        pasta, texto = _pasta(args, validar), _tarefa(args)
        return (f"Pedir ao Claude Code em {pasta.name if pasta else 'sua pasta pessoal'}",
                f"Pasta: {pasta or Path.home()}\nVai para a Anthropic, pela sua conta, com o que o Claude ler nessa pasta.\n\n{texto}")

    return Ferramenta(
        nome="abrir_claude",
        descricao="Abre o Claude Code num terminal, no projeto dito, e já entrega o pedido a ele. Use para programar, melhorar "
                  "ou consertar um projeto, ou quando pedirem o Claude Code.",
        parametros={
            "type": "object",
            "properties": {
                "projeto": {"type": "string", "description": "Só o nome do projeto, como a pessoa disse; o lugar é achado "
                            "sozinho. Vazio se ela não falou de nenhum. Nunca \"Claude Code\""},
                "tarefa": {"type": "string", "description": "O que o Claude deve fazer, completo e com as palavras da pessoa, "
                           "sem inventar detalhes. Vazio só se ela quiser apenas abrir"},
                "tela": {"type": "string", "description": "Monitor, só se ela disser"},
            },
            "required": ["projeto", "tarefa"],
        },
        executar=abrir, risco=lambda args: Risco.MUDA if str(args.get("tarefa") or "").strip() else Risco.REVERSIVEL, descrever=descrever,
        grupo="claude", limite_s=60)
