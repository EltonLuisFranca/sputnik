"""Abrir programas, arquivos e endereços, e a área de transferência."""

from __future__ import annotations

import configparser
import difflib
import os
import re
import shlex
import shutil
import unicodedata
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cerebro.contratos import (
    Contexto, ErroDeFerramenta, Ferramenta, PedidoConfirmacao, Resultado, Risco,
)

from .caminhos import resolver
from .comum import cortar, objeto, opcao, texto, visivel
from .internet import mesma_url
from .processos import rodar
from .rede import conferir_url

# Abrir um destes executaria código. Arquivo baixado nunca é executado.
_EXECUTAVEIS = {".desktop", ".appimage", ".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".lnk", ".jar",
                ".jnlp", ".run", ".url", ".flatpakref", ".flatpakrepo", ".reg", ".vbs", ".ps1", ".hta"}
_NAVEGADOR = {"navegador", "browser", "internet", "navegador de internet"}
_PADROES = {     # apelido: tipo cujo programa padrão atende
    "arquivos": "inode/directory", "gerenciador de arquivos": "inode/directory", "pastas": "inode/directory",
    "email": "x-scheme-handler/mailto", "e-mail": "x-scheme-handler/mailto",
    "editor de texto": "text/plain", "bloco de notas": "text/plain",
}
_TERMINAIS = ("ghostty", "kitty", "foot", "alacritty", "wezterm", "konsole", "gnome-terminal", "xterm")
_SESSAO = ("WAYLAND_DISPLAY", "DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE",
           "HYPRLAND_INSTANCE_SIGNATURE", "XDG_DATA_DIRS", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "PATH")


@dataclass(frozen=True)
class Programa:
    id: str
    nome: str
    comando: tuple[str, ...]
    terminal: bool
    nomes: frozenset[str]       # nome, identificador e executável
    assuntos: frozenset[str]    # categoria e palavras-chave
    visivel: bool = True        # aparece no menu de programas


def _simples(nome: str) -> str:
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
    limpar = lambda termos: frozenset(_simples(t) for t in termos if t.strip())  # noqa: E731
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


def _junto(nome: str) -> str:
    """Só letras e números: "VS Code", "vs-code" e "vscode" ficam iguais."""
    return re.sub(r"[\W_]+", "", nome)


def _procurar_programa(nome: str) -> tuple[Programa | None, list[str]]:
    """O programa, ou nomes parecidos para o modelo escolher."""
    alvo = _simples(nome)
    achado = _melhor_programa(alvo)
    if achado == (None, []):
        sem = " ".join(p for p in alvo.split() if p not in _ENFEITES)
        if sem and sem != alvo:
            achado = _melhor_programa(sem)
    return achado


def _melhor_programa(alvo: str) -> tuple[Programa | None, list[str]]:
    junto = _junto(alvo)
    if not junto:
        return None, []
    notas: list[tuple[float, bool, int, Programa]] = []
    for programa in _programas():
        nomes = {_junto(t) for t in programa.nomes}
        if junto in nomes:
            nota = 0.0
        elif junto in {_junto(t) for t in programa.assuntos}:
            nota = 1.0
        elif any(re.search(rf"\b{re.escape(alvo)}\b", t) for t in programa.nomes):
            nota = 2.0
        elif len(junto) >= 4 and any(junto in t for t in nomes):
            nota = 3.0
        else:
            # nome ouvido errado ("telegran"): só quando é bem parecido
            igual = max(difflib.SequenceMatcher(None, junto, t).ratio() for t in nomes)
            if len(junto) < 5 or igual < 0.75:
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


async def _programa_padrao(*consulta: str) -> Programa | None:
    saida = await rodar(list(consulta), limite_s=5)
    id_ = saida.texto.strip().removesuffix(".desktop")
    return next((p for p in _programas() if p.id == id_), None) if id_ and not saida.codigo else None


async def _lancar(comando: list[str], nome: str) -> None:
    """Serviço transitório do usuário: fora do grupo do cérebro, sobrevive quando ele reinicia."""
    unidade = f"sputnik-app-{re.sub(r'[^A-Za-z0-9]+', '-', nome)[:40].strip('-') or 'alvo'}-{uuid.uuid4().hex[:8]}"
    ambiente = [f"--setenv={v}" for v in _SESSAO if os.environ.get(v)]
    saida = await rodar(
        ["systemd-run", "--user", "--quiet", "--collect", f"--unit={unidade}", "--slice=app.slice",
         "--property=Type=exec", "--property=ExitType=cgroup", f"--working-directory={Path.home()}",
         "--description=Aberto pelo Sputnik", *ambiente, "--", *comando],
        limite_s=10)
    if saida.codigo:
        raise ErroDeFerramenta(f"Não deu para abrir {nome}.")


async def _abrir_programa(programa: Programa) -> Resultado:
    comando = list(programa.comando)
    if programa.terminal:
        terminal = next((t for t in (os.environ.get("TERMINAL", ""), *_TERMINAIS) if t and shutil.which(t)), None)
        if not terminal:
            raise ErroDeFerramenta(f"{programa.nome} precisa de um terminal, e não achei nenhum.")
        comando = [terminal, *([] if Path(terminal).name in ("kitty", "foot") else ["-e"]), *comando]
    await _lancar(comando, programa.nome)
    return Resultado(f"{programa.nome} aberto.")


def _executavel(caminho: Path) -> bool:
    if caminho.suffix.casefold() in _EXECUTAVEIS:
        return True
    if not os.access(caminho, os.X_OK):
        return False
    try:
        with caminho.open("rb") as arquivo:
            return arquivo.read(4).startswith((b"#!", b"\x7fELF"))
    except OSError:
        return True


async def _abrir_url(url: str, ctx: Contexto) -> Resultado:
    url = conferir_url(url)
    if ctx.externo and not mesma_url(url, ctx.urls_do_usuario):
        aceito = await ctx.confirmar(PedidoConfirmacao(
            Risco.MUDA, "Abrir no navegador um endereço que você não escreveu", visivel(url)))
        if not aceito:
            raise ErroDeFerramenta("A pessoa não autorizou abrir esse endereço.")
    await _lancar(["xdg-open", url], "endereço")
    return Resultado(f"Mandei abrir {url} no navegador.")


async def _abrir(args: dict[str, Any], ctx: Contexto) -> Resultado:
    alvo = texto(args, "alvo", 2048).strip()
    apelido = _simples(alvo)
    if re.match(r"https?://", alvo, re.I):
        return await _abrir_url(alvo, ctx)
    if re.match(r"[a-z][a-z0-9+.-]*:", alvo, re.I):
        raise ErroDeFerramenta("Só abro endereços http e https.")
    if apelido in _NAVEGADOR:
        programa = await _programa_padrao("xdg-settings", "get", "default-web-browser")
        if not programa:
            raise ErroDeFerramenta("Não há navegador padrão definido.")
        return await _abrir_programa(programa)
    if apelido in _PADROES:
        if programa := await _programa_padrao("xdg-mime", "query", "default", _PADROES[apelido]):
            return await _abrir_programa(programa)
    if apelido == "terminal":
        for nome in (Path(os.environ.get("TERMINAL", "")).name, *_TERMINAIS):
            if nome and (programa := _procurar_programa(nome)[0]):
                return await _abrir_programa(programa)
    if not alvo.startswith(("/", "~")):
        programa, parecidos = _procurar_programa(alvo)
        if programa:
            return await _abrir_programa(programa)
        if parecidos:
            raise ErroDeFerramenta(f"Há mais de um: {', '.join(parecidos)}. Use o nome completo.")
    caminho = resolver(alvo)
    if os.path.exists(caminho):
        if os.path.isfile(caminho) and _executavel(caminho):
            raise ErroDeFerramenta("Esse arquivo é um programa. Não executo arquivos por aqui.")
        await _lancar(["xdg-open", str(caminho)], caminho.name)
        return Resultado(f"Mandei abrir {caminho}.")
    if re.fullmatch(r"(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?(?:[/?#]\S*)?", alvo, re.I):
        return await _abrir_url(f"https://{alvo}", ctx)
    raise ErroDeFerramenta(f"Não achei programa, arquivo ou endereço chamado \"{alvo[:80]}\".")


async def _transferencia(args: dict[str, Any], ctx: Contexto) -> Resultado:
    if opcao(args, "acao", ("copiar", "ler")) == "copiar":
        conteudo = texto(args, "texto", 500_000)
        saida = await rodar(["wl-copy", "--type", "text/plain;charset=utf-8"],
                            entrada=conteudo, limite_s=5, soltar=True)
        if saida.codigo or saida.estourou:
            raise ErroDeFerramenta("Não deu para copiar.")
        return Resultado("Copiado.")
    saida = await rodar(["wl-paste", "--no-newline", "--type", "text"], limite_s=5)
    if saida.codigo:
        raise ErroDeFerramenta("Não há texto na área de transferência.")
    return Resultado(cortar(saida.texto, 5500), externo=True)     # em geral foi copiado de uma página


def criar(config: dict[str, Any]) -> list[Ferramenta]:
    return [
        Ferramenta(
            nome="abrir",
            descricao="Abre na tela um programa, arquivo, pasta ou site. Use quando a pessoa disser "
                      "\"abre...\". Para o navegador padrão, use \"navegador\".",
            parametros=objeto({"alvo": {"type": "string", "description": "Nome do programa, caminho ou endereço"}}),
            executar=_abrir, risco=Risco.REVERSIVEL, grupo="acoes", limite_s=90,
        ),
        Ferramenta(
            nome="area_de_transferencia",
            descricao="Copia um texto para a pessoa colar, ou lê o que ela copiou.",
            parametros=objeto({
                "acao": {"type": "string", "enum": ["copiar", "ler"]},
                "texto": {"type": "string", "description": "O que copiar"},
            }, ["acao"]),
            executar=_transferencia,
            risco=lambda args: Risco.REVERSIVEL if args.get("acao") == "copiar" else Risco.MUDA,
            descrever=lambda args: ("Ler o que está na área de transferência",
                                    "O texto copiado será entregue ao assistente."),
            grupo="acoes", limite_s=15,
        ),
    ]
