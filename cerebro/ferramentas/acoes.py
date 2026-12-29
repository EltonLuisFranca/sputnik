"""Abrir programas, arquivos e endereços, e a área de transferência."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cerebro.contratos import (
    Contexto, ErroDeFerramenta, Ferramenta, PedidoConfirmacao, Resultado, Risco,
)

from .caminhos import resolver
from .comum import cortar, objeto, opcao, texto, visivel
from .internet import mesma_url
from .janelas import Janela, Tela, abertas, achar_tela, do_programa, focar, mover
from .processos import rodar
from .programas import _NAVEGADOR, Programa, junto, procurar_programa, programa_de_terminal, programa_do_apelido, simples
from .projetos import procurar_projeto
from .rede import conferir_url

# Abrir um destes executaria código. Arquivo baixado nunca é executado.
_EXECUTAVEIS = {".desktop", ".appimage", ".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".lnk", ".jar",
                ".jnlp", ".run", ".url", ".flatpakref", ".flatpakrepo", ".reg", ".vbs", ".ps1", ".hta"}
_SITES = {      # ditos pelo nome
    "youtube": "https://www.youtube.com/", "google": "https://www.google.com/", "gmail": "https://mail.google.com/",
    "whatsapp": "https://web.whatsapp.com/", "whatsappweb": "https://web.whatsapp.com/",
    "instagram": "https://www.instagram.com/", "facebook": "https://www.facebook.com/",
    "twitter": "https://x.com/", "linkedin": "https://www.linkedin.com/", "tiktok": "https://www.tiktok.com/",
    "netflix": "https://www.netflix.com/", "twitch": "https://www.twitch.tv/", "github": "https://github.com/",
    "claude": "https://claude.ai/", "wikipedia": "https://pt.wikipedia.org/", "chatgpt": "https://chatgpt.com/", "spotify": "https://open.spotify.com/",
    "googlemaps": "https://www.google.com/maps", "maps": "https://www.google.com/maps",
    "googledrive": "https://drive.google.com/", "drive": "https://drive.google.com/",
    "googleagenda": "https://calendar.google.com/", "googlefotos": "https://photos.google.com/",
    "mercadolivre": "https://www.mercadolivre.com.br/", "amazon": "https://www.amazon.com.br/",
}
_TERMINAIS = ("ghostty", "kitty", "foot", "alacritty", "wezterm", "konsole", "gnome-terminal", "xterm")
_SESSAO = ("WAYLAND_DISPLAY", "DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE",
           "HYPRLAND_INSTANCE_SIGNATURE", "XDG_DATA_DIRS", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "PATH")


async def _lancar(comando: list[str], nome: str, pasta: Path | None = None) -> None:
    """Serviço transitório do usuário: fora do grupo do cérebro, sobrevive quando ele reinicia."""
    unidade = f"sputnik-app-{re.sub(r'[^A-Za-z0-9]+', '-', nome)[:40].strip('-') or 'alvo'}-{uuid.uuid4().hex[:8]}"
    ambiente = [f"--setenv={v}" for v in _SESSAO if os.environ.get(v)]
    saida = await rodar(
        ["systemd-run", "--user", "--quiet", "--collect", f"--unit={unidade}", "--expand-environment=no", "--slice=app.slice",
         "--property=Type=exec", "--property=ExitType=cgroup", f"--working-directory={pasta or Path.home()}",
         "--description=Aberto pelo Sputnik", *ambiente, "--", *comando],
        limite_s=10)
    if saida.codigo:
        raise ErroDeFerramenta(f"Não deu para abrir {nome}.")


async def _janela_nova(antes: list[Janela], espera_s: float) -> Janela | None:
    """Só vale dizer que abriu depois de ver uma janela nova."""
    conhecidas = {j.endereco for j in antes}
    for _ in range(int(espera_s / 0.2)):
        if nova := next((j for j in await abertas() or () if j.endereco not in conhecidas), None):
            return nova
        await asyncio.sleep(0.2)
    return None


@dataclass(frozen=True)
class Plano:
    """O que vai ser executado para abrir alguma coisa."""

    nome: str
    comando: list[str]
    programa: Programa | None = None        # de quem é a janela em que vai aparecer
    dentro: bool = False                    # abre algo num programa, que pode já estar aberto
    pasta: Path | None = None               # onde começa; vazio: a pasta pessoal


def _do_programa(programa: Programa, pasta: Path | None = None) -> Plano:
    comando = list(programa.comando)
    if programa.terminal:
        terminal = next((t for t in (os.environ.get("TERMINAL", ""), *_TERMINAIS) if t and shutil.which(t)), None)
        if not terminal:
            raise ErroDeFerramenta(f"{programa.nome} precisa de um terminal, e não achei nenhum.")
        comando = [terminal, *([] if Path(terminal).name in ("kitty", "foot") else ["-e"]), *comando]
    return Plano(programa.nome, comando, programa, pasta=pasta)


async def _executar_plano(plano: Plano, tela: Tela | None) -> Resultado:
    antes = await abertas()
    await _lancar(plano.comando, plano.nome, plano.pasta)
    if antes is None:
        return Resultado(f"Mandei abrir {plano.nome}.")
    existentes = do_programa(antes, plano.programa) if plano.programa else []
    # Endereço num navegador já aberto vira uma aba: não há janela nova para esperar.
    nova = await _janela_nova(antes, 1.6 if plano.dentro and existentes else 6)
    janela = nova or next(iter(existentes), None)
    if not janela:
        return Resultado(f"Mandei abrir {plano.nome}, mas a janela ainda não apareceu.")
    if tela:
        await mover(janela, tela)
    await focar(janela)
    onde = f" em {plano.programa.nome}" if plano.dentro and plano.programa else ""
    onde += " na tela pedida" if tela else ""
    if nova or plano.dentro:
        aba = " Já numa aba nova; não falta abrir nada." if plano.dentro and "." in plano.nome else ""
        return Resultado(f"Aberto: {plano.nome}{onde}.{aba}")
    return Resultado(f"{plano.nome} já estava aberto. Trouxe para a frente{onde}.")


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


async def _de_endereco(url: str, com: Programa | None, ctx: Contexto) -> Plano:
    url = conferir_url(url)
    if ctx.externo and url not in _SITES.values() and not mesma_url(url, ctx.urls_do_usuario):
        aceito = await ctx.confirmar(PedidoConfirmacao(
            Risco.MUDA, "Abrir no navegador um endereço que você não escreveu", visivel(url)))
        if not aceito:
            raise ErroDeFerramenta("A pessoa não autorizou abrir esse endereço.")
    site = re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
    if com:
        return Plano(site, [*com.comando, url], com, dentro=True)
    return Plano(site, ["xdg-open", url], await programa_do_apelido("navegador"), dentro=True)


async def _planejar(alvo: str, com: Programa | None, ctx: Contexto) -> Plano:
    apelido = simples(alvo)
    if re.match(r"https?://", alvo, re.I):
        return await _de_endereco(alvo, com, ctx)
    if re.match(r"[a-z][a-z0-9+.-]*:", alvo, re.I):
        raise ErroDeFerramenta("Só abro endereços http e https.")
    if programa := await programa_do_apelido(apelido):
        return _do_programa(com or programa if apelido in _NAVEGADOR else programa)
    if apelido in _NAVEGADOR:
        raise ErroDeFerramenta("Não há navegador padrão definido.")
    if apelido == "terminal":
        for nome in (Path(os.environ.get("TERMINAL", "")).name, *_TERMINAIS):
            if nome and (programa := procurar_programa(nome)[0]):
                return _do_programa(programa)
    # "Abre o projeto tal", "abre tal no VS Code": o nome é de uma pasta, onde quer que ela esteja.
    if (com and junto(apelido) not in _SITES or re.search(r"\b(?:projeto|repositorio)\b", apelido)) \
            and not os.path.exists(resolver(alvo) if not alvo.startswith("~") or alvo[1:2] in ("", "/") else "/") \
            and (projeto := procurar_projeto(alvo)):
        alvo = str(projeto)
    if not alvo.startswith(("/", "~")):
        # "Claude" sozinho é o site; com "Code", ou pedindo um terminal, é o programa.
        pelo_terminal = com is not None and "terminal" in com.assuntos
        programa, parecidos = procurar_programa(alvo)
        do_menu = programa and programa.visivel and junto(apelido) in {junto(n) for n in programa.nomes}
        if not do_menu and (pelo_terminal or junto(apelido) not in _SITES) and (certo := programa_de_terminal(alvo)):
            return _do_programa(certo)
        site = _SITES.get(junto(re.sub(r"^(?:o |a )?(?:site )?(?:do |da |de )?", "", apelido)))
        instalado = programa and junto(apelido) in {junto(n) for n in programa.nomes}
        if site and (com or not instalado):
            return await _de_endereco(site, com, ctx)
        if programa:
            return _do_programa(programa)
        if parecidos:
            raise ErroDeFerramenta(f"Há mais de um: {', '.join(parecidos)}. Use o nome completo.")
    caminho = resolver(alvo)
    if os.path.exists(caminho):
        if os.path.isfile(caminho) and _executavel(caminho):
            raise ErroDeFerramenta("Esse arquivo é um programa. Não executo arquivos por aqui.")
        if com and com.terminal and caminho.is_dir():
            return _do_programa(com, caminho)
        if com and not com.terminal:
            return Plano(caminho.name, [*com.comando, str(caminho)], com, dentro=True)
        return Plano(caminho.name, ["xdg-open", str(caminho)])
    if re.fullmatch(r"(?:[\w-]+\.)+[a-z]{2,}(?::\d+)?(?:[/?#]\S*)?", alvo, re.I):
        return await _de_endereco(f"https://{alvo}", com, ctx)
    raise ErroDeFerramenta(f"Não achei programa, arquivo ou site chamado \"{alvo[:80]}\". Se for um site, "
                           "chame de novo com o endereço completo.")


async def _abrir(args: dict[str, Any], ctx: Contexto, apelidos: dict[str, Any]) -> Resultado:
    alvo = texto(args, "alvo", 2048).strip()
    com, tela = None, None
    if pedido := texto(args, "com", 200, padrao="").strip():
        com = await programa_do_apelido(simples(pedido)) or programa_de_terminal(pedido) or procurar_programa(pedido)[0]
        if not com:
            raise ErroDeFerramenta(f"Não achei o programa \"{pedido[:80]}\".")
    if pedido := texto(args, "tela", 100, padrao="").strip():
        tela = await achar_tela(pedido, apelidos)
    return await _executar_plano(await _planejar(alvo, com, ctx), tela)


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
    apelidos = config.get("telas") or {}

    async def abrir(args: dict[str, Any], ctx: Contexto) -> Resultado:
        return await _abrir(args, ctx, apelidos)
    return [
        Ferramenta(
            nome="abrir",
            descricao="Abre na tela um programa (também os de terminal, como Claude Code), arquivo, pasta ou site. "
                      "Use quando a pessoa disser \"abre...\". Para fechar, use janela.",
            parametros=objeto({
                "alvo": {"type": "string", "description": "Programa, pasta, arquivo ou site, como a pessoa disse. "
                                                          "\"navegador\" só se ela não disser qual"},
                "com": {"type": "string", "description": "Programa em que deve abrir, se ela disser. \"No Google "
                        "Chrome, abre o YouTube\": alvo YouTube, com Google Chrome"},
                "tela": {"type": "string", "description": "Monitor, só se ela disser. \"Abre o Chrome na tela LG\": LG"},
            }, ["alvo"]),
            executar=abrir, risco=Risco.REVERSIVEL, grupo="acoes", limite_s=90,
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
