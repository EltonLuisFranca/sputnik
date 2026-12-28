"""Abrir programas, arquivos e endereços, e a área de transferência."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from cerebro.contratos import (
    Contexto, ErroDeFerramenta, Ferramenta, PedidoConfirmacao, Resultado, Risco,
)

from .caminhos import resolver
from .comum import cortar, objeto, opcao, texto, visivel
from .internet import mesma_url
from .janelas import Janela, abertas, do_programa, focar
from .processos import rodar
from .programas import _NAVEGADOR, Programa, procurar_programa, programa_do_apelido, simples
from .rede import conferir_url

# Abrir um destes executaria código. Arquivo baixado nunca é executado.
_EXECUTAVEIS = {".desktop", ".appimage", ".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".lnk", ".jar",
                ".jnlp", ".run", ".url", ".flatpakref", ".flatpakrepo", ".reg", ".vbs", ".ps1", ".hta"}
_TERMINAIS = ("ghostty", "kitty", "foot", "alacritty", "wezterm", "konsole", "gnome-terminal", "xterm")
_SESSAO = ("WAYLAND_DISPLAY", "DISPLAY", "XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE",
           "HYPRLAND_INSTANCE_SIGNATURE", "XDG_DATA_DIRS", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "PATH")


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


async def _apareceu(antes: list[Janela], espera_s: float = 5) -> bool:
    """Só vale dizer que abriu depois de ver uma janela nova."""
    conhecidas = {j.endereco for j in antes}
    for _ in range(int(espera_s / 0.2)):
        if any(j.endereco not in conhecidas for j in await abertas() or ()):
            return True
        await asyncio.sleep(0.2)
    return False


async def _abrir_programa(programa: Programa) -> Resultado:
    comando = list(programa.comando)
    if programa.terminal:
        terminal = next((t for t in (os.environ.get("TERMINAL", ""), *_TERMINAIS) if t and shutil.which(t)), None)
        if not terminal:
            raise ErroDeFerramenta(f"{programa.nome} precisa de um terminal, e não achei nenhum.")
        comando = [terminal, *([] if Path(terminal).name in ("kitty", "foot") else ["-e"]), *comando]
    antes = await abertas()
    await _lancar(comando, programa.nome)
    if antes is None:
        return Resultado(f"Mandei abrir {programa.nome}.")
    if await _apareceu(antes):
        return Resultado(f"{programa.nome} aberto.")
    if antes and (existentes := do_programa(antes, programa)):
        await focar(existentes[0])
        return Resultado(f"{programa.nome} já estava aberto. Trouxe para a frente.")
    return Resultado(f"Mandei abrir {programa.nome}, mas a janela ainda não apareceu.")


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
    apelido = simples(alvo)
    if re.match(r"https?://", alvo, re.I):
        return await _abrir_url(alvo, ctx)
    if re.match(r"[a-z][a-z0-9+.-]*:", alvo, re.I):
        raise ErroDeFerramenta("Só abro endereços http e https.")
    if programa := await programa_do_apelido(apelido):
        return await _abrir_programa(programa)
    if apelido in _NAVEGADOR:
        raise ErroDeFerramenta("Não há navegador padrão definido.")
    if apelido == "terminal":
        for nome in (Path(os.environ.get("TERMINAL", "")).name, *_TERMINAIS):
            if nome and (programa := procurar_programa(nome)[0]):
                return await _abrir_programa(programa)
    if not alvo.startswith(("/", "~")):
        programa, parecidos = procurar_programa(alvo)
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
                      "\"abre...\". Não fecha nada: para fechar, use janela.",
            parametros=objeto({"alvo": {"type": "string", "description": "O nome que a pessoa disse, como \"Google Chrome\", ou caminho, ou "
                                                                  "endereço. \"navegador\" só se ela não disser qual"}}),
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
