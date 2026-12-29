"""Investigar o computador por comandos, sem pedir licença a cada um, porque nada aqui consegue mudar nada.

A garantia não vem de adivinhar o que o comando faz: ele roda num shell dentro do bubblewrap, com o disco
inteiro em somente leitura, sem rede, sem soquetes, sem ver outros processos e com as pastas de segredos vazias.

O estado vivo da máquina (processos, serviços, contêineres) não existe lá dentro. Uma lista fechada de comandos
de consulta roda fora, sem shell e com os argumentos conferidos; o que vier depois do `|` volta para a caixa.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco

from .caminhos import _PASTAS_SECRETAS, casa, e_segredo, resolver
from .comandos import _SYSTEMCTL_LEITURA, ROOT
from .comum import objeto, texto
from .processos import rodar
from .projetos import procurar_projeto, projetos

LIMITE_S = 40
SAIDA = 3000
VAZIO = ("(não mostrou nada. Isso não responde: o nome ou o lugar pode estar errado. Tente outro comando, "
         "com uma palavra só e -i, antes de concluir)")

JULGAR = "[Isto responde mesmo ao que a pessoa perguntou? Se sim, responda. Se não, investigue de outro jeito.]"
# Bibliotecas baixadas enchem qualquer busca e escondem o que é da pessoa.
_GREP = ('grep() { command grep --exclude-dir={node_modules,.venv,venv,site-packages,.git,__pycache__,.cache,vendor} "$@"; }\n')


# ── consultas ao estado vivo ──

def _so(*verbos: str, proibido: str = r"(?!)") -> Callable[[list[str]], bool]:
    """O primeiro argumento tem de ser um destes: opção antes dele poderia apontar para outro lugar."""
    return lambda a: bool(a) and a[0] in verbos and not any(re.match(proibido, x) for x in a)


def _sem(proibido: str) -> Callable[[list[str]], bool]:
    return lambda a: not any(re.match(proibido, x) for x in a)


def _ip(a: list[str]) -> bool:
    palavras = [x for x in a if not x.startswith("-")]
    return _sem(r"-b(?!r)|-n|--?(?:batch|netns|force)")(a) and bool(palavras) and palavras[0] in {
        "a", "addr", "address", "l", "link", "r", "route", "n", "neigh"} and (
        len(palavras) == 1 or palavras[1] in {"show", "list", "ls", "get"})


def _systemctl(a: list[str]) -> bool:
    """Antes do verbo, só opções sem valor: em `-t status restart x`, o verbo é o restart."""
    i = 0
    while i < len(a) and a[i] in {"--user", "--system", "--failed", "--all", "-a", "-l", "--full", "--no-pager", "--no-legend", "--plain"}:
        i += 1
    return (i == len(a) or a[i] in _SYSTEMCTL_LEITURA - {"show"}) and _sem(r"-H|--ho|-M|--ma|--ro|--im")(a)


def _ps(a: list[str]) -> bool:
    """`ps e` e a coluna `environ` mostrariam o ambiente dos programas, com chaves."""
    return not any("environ" in x.lower() or re.fullmatch(r"[A-Za-z]*e[A-Za-z]*", x) for x in a)


def _nmcli(a: list[str]) -> bool:
    palavras = [x for x in a if not x.startswith("-")]
    return _sem(r"-s$|--s|-a$|--ask")(a) and len(palavras) < 4 and (not palavras or palavras[0] in {
        "general", "device", "connection", "d", "c", "g"}) and set(palavras[1:2]) <= {"status", "show"}


VIVOS: dict[str, Callable[[list[str]], bool]] = {
    "ps": _ps,
    "pgrep": _sem(r"(?!)"), "free": _sem(r"-s|--seconds|-c|--count"), "uptime": _sem(r"(?!)"),
    "df": _sem(r"(?!)"), "lsblk": _sem(r"(?!)"), "findmnt": _sem(r"-p|--poll"), "sensors": _sem(r"-s|--set|-c|--config"),
    "ss": _sem(r"-K|--kill|-D|--diag|-F|--filter|-E|--events|-[A-Za-z]*[KDFE]"), "lspci": _sem(r"(?!)"), "lsusb": _sem(r"(?!)"),
    "who": _sem(r"(?!)"), "ip": _ip, "nmcli": _nmcli,
    "systemctl": _systemctl,
    "journalctl": _sem(r"--(?:vacuum|rot|flu|syn|reli|smart|upd|set|curs|int|ver|for|fol|dir|fil|roo|ima|mac)|-[A-Za-z]*[fDM]|-c"),
    "docker": lambda a: _so("ps", "images", "logs", "port", "version", proibido=r"-[a-z]*f|--fo(?!rmat)|--filter$")(a)
    or a[:2] == ["stats", "--no-stream"],
    # Um só, sem mais nada: `clients --batch ...` ainda executaria o resto.
    "hyprctl": lambda a: len(v := [x for x in a if x != "-j"]) == 1 and v[0] in {
        "clients", "monitors", "workspaces", "activewindow", "version", "devices", "layers", "binds"},
    "wpctl": _so("status", "inspect", "get-volume"), "pactl": _so("list", "info"),
    # -Q consulta; sem -c, -d etc. não há como instalar nem remover por aqui.
    "pacman": lambda a: bool(a) and re.fullmatch(r"-(?:Q[a-z]*|Ss|Si|Fl?)", a[0]) is not None
    and _sem(r"--(?!info|list|search|owns|explicit|deps|unrequired|upgrades|foreign|quiet)")(a[1:]),
}


def _primeiro_trecho(comando: str) -> tuple[str, str, bool]:
    """(antes do primeiro `|`, depois dele, há algo de shell no primeiro). Respeita as aspas."""
    aspas, i, sujo = "", 0, False
    while i < len(comando):
        c = comando[i]
        if c == "\\" and aspas != "'":
            i += 2
            continue
        if aspas:
            if c == aspas:
                aspas = ""
            elif aspas == '"' and c in "$`":
                sujo = True
        elif c in "'\"":
            aspas = c
        elif c == "|":
            if comando[i:i + 2] == "||":
                return comando, "", True
            return comando[:i], comando[i + 1:], sujo
        elif c in ";&<>`$()\n*?":
            sujo = True
        i += 1
    return comando, "", sujo


def _limpar(comando: str) -> str:
    """Enfeites que não mudam o resultado e atrapalhariam a conferência."""
    return re.sub(r"\s*(?:2>\s*/dev/null|2>&1|\|\|\s*true\s*$)", "", comando).strip()


# ── a caixa ──

def _soquetes() -> list[Path]:
    """Soquetes fora de /run e /tmp. Somente leitura não impede de falar com o programa do outro lado."""
    try:
        linhas = Path("/proc/net/unix").read_text().splitlines()[1:]
    except OSError:
        return []
    nomes = {c[7] for x in linhas if len(c := x.split(None, 7)) == 8 and c[7].startswith("/")}
    return [p for n in sorted(nomes) if not re.match(r"/(?:var/)?(?:run|tmp)/", n) and os.path.exists(p := Path(os.path.realpath(n)))
            and p.is_socket()]


def _caixa(pasta: Path) -> list[str]:
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise ErroDeFerramenta("Falta o programa bubblewrap (bwrap), que é o que impede os comandos de mudar algo.")
    args = [bwrap, "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/run"]
    if Path("/var/tmp").is_dir():
        args += ["--tmpfs", "/var/tmp"]
    if casa().is_relative_to("/tmp"):
        args += ["--ro-bind", str(casa()), str(casa())]
    for soquete in _soquetes():
        args += ["--ro-bind", "/dev/null", str(soquete)]
    vistos: set[Path] = set()
    for padrao in _PASTAS_SECRETAS:
        for achado in casa().glob(padrao):
            real = Path(os.path.realpath(achado))
            if real in vistos or not real.exists() or any(real.is_relative_to(v) for v in vistos) or real == casa():
                continue
            vistos.add(real)
            args += ["--tmpfs", str(real)] if real.is_dir() else ["--ro-bind", "/dev/null", str(real)]
    return [*args, "--unshare-all", "--die-with-parent", "--new-session", "--setenv", "GIT_OPTIONAL_LOCKS", "0",
            "--chdir", str(pasta), "--"]


_SEGREDO = re.compile(
    r"(?i)((?:[\w.-]*(?:passw|senha|secret|segredo|token|api[_-]?key|private[_-]?key|credential|chave)[\w.-]*)[\"']?\s*[=:]\s*[\"']?)"
    r"(?!\s)[^\s\"',;]{6,}|(\b(?:Bearer|Basic) )[\w.~+/=-]{8,}|(://[^\s:/@]+:)[^\s@/]+(?=@)"
    r"|\b(?:(?:sk|pk|rk|ghp|gho|xox[bp]|glpat)[-_][\w-]{8,}|AKIA\w{12,}|eyJ[\w-]{10,}\.[\w.-]+)")


def sem_segredos(saida: str) -> str:
    return _SEGREDO.sub(lambda m: next((g for g in m.groups() if g), "") + "[oculto]", saida)


# O systemd culpa o programa (`spawning /usr/bin/sh: No such file`) quando o que falta é a pasta.
_SYSTEMD = {"status=200/CHDIR": "a pasta de trabalho do serviço (WorkingDirectory) não existe",
            "status=203/EXEC": "o programa do serviço não existe ou não pode ser executado",
            "status=217/USER": "o usuário configurado no serviço não existe"}
_SEM_UNIDADE = re.compile(r"^Unit \S+ could not be found|^-- No entries --", re.M)


def _dica(comando: str, saida: str) -> str:
    if "Read-only file system" in saida:
        return "Aqui só dá para olhar. Para mudar algo, use executar, que pede autorização."
    if re.search(r"Could not resolve|Temporary failure in name|Network is unreachable|Couldn't connect", saida):
        return "Aqui não há internet. Para isso, use pesquisar ou ler_pagina."
    if fora := {p for p in re.findall(r"(?:^|[|;&(])\s*([\w-]+)", comando) if p in VIVOS} - {"df"}:
        return f"{', '.join(sorted(fora))}: só funciona sendo o primeiro comando da linha, sozinho ou seguido de |."
    return ""


def _guarda_segredo(caminho: str, pasta: Path) -> bool:
    try:
        return e_segredo(Path(os.path.realpath(pasta / Path(caminho).expanduser())))
    except (OSError, RuntimeError, ValueError):
        return False


async def _investigar(args: dict[str, Any], ctx: Contexto) -> Resultado:
    comando = _limpar(texto(args, "comando", 4000).strip().removeprefix("$ "))
    if not comando:
        raise ErroDeFerramenta("O comando está vazio.")
    pasta = resolver(texto(args, "pasta", padrao="~") or "~")
    if e_segredo(pasta):
        raise ErroDeFerramenta(f"Não dá para usar a pasta {pasta}.")
    avisos: list[str] = []
    if not os.path.isdir(pasta) and (projeto := procurar_projeto(str(args.get("pasta")))) and not e_segredo(projeto):
        pasta = projeto
        avisos.append(f"[rodei em {pasta}]")
    if not os.path.isdir(pasta):    # o modelo escreve "pasta pessoal", ou um nome que ouviu
        pasta = casa()
        if "pessoal" not in str(args.get("pasta")):
            avisos.append(f"[a pasta {args.get('pasta')} não existe; rodei na pasta pessoal]")
    if pasta.is_relative_to("/tmp") and not pasta.is_relative_to(casa()):
        raise ErroDeFerramenta("Aqui a pasta /tmp aparece vazia. Use buscar_arquivos.")
    if secreto := next((p for p in re.split(r"[\s'\"=|;&<>()]+", comando) if p and "." in p and "*" not in p
                        and not p.startswith("-") and _guarda_segredo(p, pasta)), ""):
        raise ErroDeFerramenta(f"{secreto} guarda segredos e não é aberto por aqui.")
    pedido = comando
    primeiro, resto, sujo = _primeiro_trecho(comando)
    try:
        partes = shlex.split(primeiro)
    except ValueError:
        raise ErroDeFerramenta("As aspas do comando não fecham.") from None
    if partes and partes[0] in ROOT:
        raise ErroDeFerramenta("Aqui não há administrador. Tente sem ele.")
    ctx.informar("Investigando", None)
    entrada = None
    if partes and partes[0] in VIVOS:
        nome, resto_args = partes[0], partes[1:]
        if sujo:
            raise ErroDeFerramenta(f"{nome} vai sozinho ou seguido de |, sem ; && > nem $. Um comando por vez.")
        if not VIVOS[nome](resto_args):
            raise ErroDeFerramenta(f"Desse jeito {nome} poderia mudar algo ou não terminar. Aqui, só consultas.")
        saida = await rodar([nome, *resto_args], limite_s=20, limite_saida=SAIDA if not resto.strip() else 400_000)
        if nome in ("systemctl", "journalctl") and "--user" not in resto_args and _SEM_UNIDADE.search(saida.texto):
            # O modelo quase nunca lembra que o serviço pode ser do usuário.
            do_usuario = await rodar([nome, "--user", *resto_args], limite_s=20, limite_saida=SAIDA if not resto.strip() else 400_000)
            if not _SEM_UNIDADE.search(do_usuario.texto):
                saida = do_usuario
                avisos.append("[é um serviço do usuário: use --user]")
        avisos += [f"[{codigo} quer dizer: {motivo}]" for codigo, motivo in _SYSTEMD.items() if codigo in saida.texto]
        entrada = saida.texto
        comando = resto.strip()
    if comando and (entrada is None or resto.strip()):
        saida = await rodar(["nice", "-n", "10", *_caixa(pasta), "bash", "-c", _GREP + comando], entrada=entrada,
                            limite_s=LIMITE_S, limite_saida=SAIDA)
    if entrada and entrada.strip() and not saida.texto.strip():
        # O filtro do modelo costuma errar a palavra; sem ele, a resposta estava ali.
        avisos.append("[o filtro não achou nada; sem ele, saiu isto]\n" + sem_segredos(entrada).strip()[:1500])
        saida.texto = " "
    linhas = avisos if avisos and saida.texto == " " else [*avisos, sem_segredos(saida.texto).strip() or VAZIO]
    if saida.estourou:
        linhas.append("[demorou demais e foi parado: procure numa pasta menor]")
    elif saida.codigo and saida.texto.strip():
        linhas.append(f"[o comando terminou com código {saida.codigo}]")
    if dica := _dica(pedido, saida.texto) if saida.codigo else "":
        linhas.append(dica)
    linhas = [x if len(x) < 300 else x[:300] + "…" for x in "\n".join(linhas).splitlines()]
    linhas.append(JULGAR)
    # Não achar nada também é resposta: só conta como falha o que nem chegou a rodar.
    return Resultado("\n".join(linhas), externo=True)


def criar(config: dict[str, Any]) -> list[Ferramenta]:
    try:
        pastas = sorted((p.name for p in casa().iterdir() if p.is_dir() and not p.name.startswith(".")), key=str.casefold)
    except OSError:
        pastas = []
    onde = ", ".join(p.curta for p in projetos())[:900]
    return [Ferramenta(
        nome="investigar",
        descricao="Roda um comando de terminal só para olhar: achar arquivos, ler registros, ver processos, serviços, "
                  "contêineres, git. Não muda nada. Use quantas vezes precisar, lendo cada resultado.",
        parametros=objeto({
            "contar": {"type": "string", "description": "Uma frase curta, falada à pessoa agora: o que o resultado anterior "
                       "mostrou e o que você vai olhar. Ex.: \"Não era esse, vou ver nos registros.\" Sem citar o comando"},
            "comando": {"type": "string", "description": "Linha de bash, com | se quiser. Limite a saída com head ou grep. "
                        "Ex.: rg -il erro ~/Projects | head"},
            "pasta": {"type": "string", "description": "Onde rodar. Vazio: pasta pessoal"
                      + (f", que tem {', '.join(pastas)[:300]}" if pastas else "")
                      + (f". Projetos: {onde}" if onde else "")},
        }, ["contar", "comando"]),
        executar=_investigar, risco=Risco.LEITURA, grupo="sistema", limite_s=LIMITE_S + 25)]
