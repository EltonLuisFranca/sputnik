"""Programas instalados: acha pelo nome do jeito que a pessoa fala."""

from __future__ import annotations

import configparser
import difflib
import os
import pwd
import re
import shlex
import shutil
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .processos import rodar

_NAVEGADOR = {"navegador", "browser", "internet", "navegador de internet"}
_PADROES = {     # apelido: tipo cujo programa padrão atende
    "arquivos": "inode/directory", "gerenciador de arquivos": "inode/directory", "pastas": "inode/directory",
    "email": "x-scheme-handler/mailto", "e-mail": "x-scheme-handler/mailto",
    "editor de texto": "text/plain", "bloco de notas": "text/plain",
}


@dataclass(frozen=True)
class Programa:
    id: str
    nome: str
    comando: tuple[str, ...]
    terminal: bool
    nomes: frozenset[str]       # nome, identificador e executável
    assuntos: frozenset[str]    # categoria e palavras-chave
    visivel: bool = True        # aparece no menu de programas


def simples(nome: str) -> str:
    sem = unicodedata.normalize("NFKD", nome)
    return "".join(c for c in sem if not unicodedata.combining(c)).casefold().strip()


def _pastas_de_programas() -> list[Path]:
    dados = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local/share")
    outras = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share:/var/lib/flatpak/exports/share"
    return [Path(p) / "applications" for p in [dados, *outras.split(":")] if p]


def _ler_desktop(arquivo: Path, id_: str) -> Programa | None:
    leitor = configparser.RawConfigParser(strict=False, delimiters=("=",), comment_prefixes=("#",))
    leitor.optionxform = str
    try:
        leitor.read_string(arquivo.read_text("utf-8", "replace"))
        dados = leitor["Desktop Entry"]
        # Códigos de campo (%u, %F) são trocados por arquivos, que aqui não há.
        comando = [re.sub(r"%[a-zA-Z]", "", p) if not re.fullmatch(r"%[a-zA-Z]", p) else ""
                   for p in shlex.split(dados.get("Exec", ""))]
    except (OSError, configparser.Error, KeyError, ValueError):
        return None
    comando = [p.replace("%%", "%") for p in comando if p]
    if not comando or dados.get("Type", "Application") != "Application" or dados.get("Hidden") == "true":
        return None
    nome = dados.get("Name[pt_BR]") or dados.get("Name[pt]") or dados.get("Name") or id_
    nomes = [nome, dados.get("Name", ""), id_, Path(comando[0]).name]
    assuntos = []
    if dados.get("NoDisplay") != "true":
        for chave in ("GenericName[pt_BR]", "GenericName", "Keywords[pt_BR]", "Keywords"):
            assuntos += dados.get(chave, "").split(";")
    limpar = lambda termos: frozenset(simples(t) for t in termos if t.strip())  # noqa: E731
    return Programa(id_, nome, tuple(comando), dados.get("Terminal") == "true", limpar(nomes), limpar(assuntos),
                    dados.get("NoDisplay") != "true")


def _programas() -> Iterator[Programa]:
    vistos = set()
    for pasta in _pastas_de_programas():
        for arquivo in sorted(pasta.rglob("*.desktop")):
            id_ = str(arquivo.relative_to(pasta)).replace("/", "-").removesuffix(".desktop")
            if id_ not in vistos:     # a pasta do usuário vence a do sistema
                vistos.add(id_)
                if programa := _ler_desktop(arquivo, id_):
                    yield programa


# Palavras que a pessoa fala em volta do nome: "o Zen", "navegador Zen", "programa Steam".
_ENFEITES = {"o", "a", "os", "as", "meu", "minha", "app", "aplicativo", "programa", "navegador", "editor"}


def junto(nome: str) -> str:
    """Só letras e números: "VS Code", "vs-code" e "vscode" ficam iguais."""
    return re.sub(r"[\W_]+", "", nome)


def procurar_programa(nome: str) -> tuple[Programa | None, list[str]]:
    """O programa, ou nomes parecidos para o modelo escolher."""
    alvo = simples(nome)
    achado = _melhor_programa(alvo)
    if achado == (None, []):
        sem = " ".join(p for p in alvo.split() if p not in _ENFEITES)
        if sem and sem != alvo:
            achado = _melhor_programa(sem)
    return achado


# Programas que vivem no terminal e não têm atalho no menu. Lista fechada: abrir "qualquer comando" pelo
# nome deixaria um engano da transcrição desligar o computador.
_DE_TERMINAL = {
    "claude": ("Claude Code", "claude code", "claude"), "codex": ("Codex", "codex"), "opencode": ("OpenCode", "opencode"),
    "gemini": ("Gemini CLI", "gemini cli"), "htop": ("htop", "htop"), "btop": ("btop", "btop"), "nvtop": ("nvtop", "nvtop"),
    "nvim": ("Neovim", "neovim", "nvim"), "lazygit": ("lazygit", "lazygit"), "lazydocker": ("lazydocker", "lazydocker"),
    "yazi": ("yazi", "yazi"), "ncdu": ("ncdu", "ncdu"), "cmatrix": ("cmatrix", "cmatrix"),
}
_NUM_TERMINAL = re.compile(r"^(?:(?:um|uma|o|a|novo|nova) )*(?:terminal|janela|aba)(?: (?:com|do|de|no|na|rodando|para|o|a|um|uma))+ "
                           r"|(?: (?:no|em|num|nesse|neste|dentro do))+(?: um| novo)* terminal(?: novo)?$")


def achar_comando(nome: str) -> str | None:
    """O serviço do usuário não herda o PATH do terminal, daí os lugares comuns de instalação."""
    casa = Path.home()
    if achado := shutil.which(nome):
        return achado
    versoes = [*casa.glob(f".config/nvm/versions/node/*/bin/{nome}"), *casa.glob(f".nvm/versions/node/*/bin/{nome}")]
    lugares = [*sorted(versoes, key=lambda p: p.stat().st_mtime, reverse=True),
               *(casa / p / nome for p in (".local/bin", ".claude/local", ".cargo/bin", ".bun/bin", "go/bin", ".npm-global/bin"))]
    return next((str(p) for p in lugares if os.access(p, os.X_OK)), None)


def programa_de_terminal(pedido: str) -> Programa | None:
    """"Claude Code", "um terminal com o Claude Code": abre num terminal, que continua aberto depois."""
    alvo = junto(_NUM_TERMINAL.sub("", " ".join(simples(pedido).split())))
    if len(alvo) < 4:
        return None
    notas = [(difflib.SequenceMatcher(None, alvo, junto(n)).ratio(), comando, nomes[0])
             for comando, nomes in _DE_TERMINAL.items() for n in nomes[1:]]
    nota, comando, nome = max(notas)
    # "Cloud Code" é como a transcrição ouve "Claude Code"; em nome curto, só o exato.
    if nota < (0.82 if len(alvo) > 7 else 1):
        return None
    if not (caminho := achar_comando(comando)):
        return None
    # Pelo shell da pessoa, para ter o mesmo ambiente de quando ela mesma abre.
    shell = pwd.getpwuid(os.getuid()).pw_shell or "/bin/bash"
    return Programa(comando, nome, (shell, "-ic", f"{shlex.quote(caminho)}; exec {shlex.quote(shell)} -i"), True,
                    frozenset({comando}), frozenset())


def _melhor_programa(alvo: str) -> tuple[Programa | None, list[str]]:
    colado = junto(alvo)
    if not colado:
        return None, []
    notas: list[tuple[float, bool, int, Programa]] = []
    for programa in _programas():
        nomes = {junto(t) for t in programa.nomes}
        if colado in nomes:
            nota = 0.0
        elif colado in {junto(t) for t in programa.assuntos}:
            nota = 1.0
        elif any(re.search(rf"\b{re.escape(alvo)}\b", t) for t in programa.nomes):
            nota = 2.0
        elif len(colado) >= 4 and any(colado in t for t in nomes):
            nota = 3.0
        else:
            # nome ouvido errado ("telegran"): só quando é bem parecido
            igual = max(difflib.SequenceMatcher(None, colado, t).ratio() for t in nomes)
            if len(colado) < 5 or igual < 0.75:
                continue
            nota = 5.0 - igual
        notas.append((nota, not programa.visivel, len(programa.nome), programa))
    if not notas:
        return None, []
    notas.sort(key=lambda n: (n[0], n[1], n[2], n[3].id))
    melhor = notas[0]
    empatados = [n[3].nome for n in notas if n[:2] == melhor[:2]]
    if melhor[0] >= 1 and len(set(empatados)) > 1:
        return None, list(dict.fromkeys(empatados))[:6]
    return melhor[3], []


async def programa_padrao(*consulta: str) -> Programa | None:
    saida = await rodar(list(consulta), limite_s=5)
    id_ = saida.texto.strip().removesuffix(".desktop")
    return next((p for p in _programas() if p.id == id_), None) if id_ and not saida.codigo else None


def nome_do_programa(classe: str) -> str:
    """O nome que a pessoa conhece, a partir da classe da janela."""
    alvo = junto(simples(classe))
    achados = [p for p in _programas() if alvo in {junto(n) for n in p.nomes}]
    return min(achados, key=lambda p: not p.visivel).nome if achados else classe


async def programa_do_apelido(apelido: str) -> Programa | None:
    """"navegador", "arquivos", "email": o programa padrão da pessoa."""
    if apelido in _NAVEGADOR:
        return await programa_padrao("xdg-settings", "get", "default-web-browser")
    if apelido in _PADROES:
        return await programa_padrao("xdg-mime", "query", "default", _PADROES[apelido])
    return None
