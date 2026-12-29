"""Informações da máquina e controle de som e de reprodução."""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco

from .acoes import lancar
from .comum import inteiro, objeto, opcao, tamanho
from .processos import rodar
from .programas import procurar_programa

_DIAS = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira", "sábado",
         "domingo")
_SAIDA = "@DEFAULT_AUDIO_SINK@"


async def _hora() -> str:
    agora = datetime.now().astimezone()
    return f"{_DIAS[agora.weekday()]}, {agora:%d/%m/%Y, %H:%M} ({agora:%Z})"


async def _disco() -> str:
    pontos = ["/", str(Path.home())]
    for linha in Path("/proc/mounts").read_text().splitlines():
        ponto = linha.split()[1].encode().decode("unicode_escape")
        if ponto.startswith(("/mnt/", "/media/", "/run/media/", "/home/")):
            pontos.append(ponto)
    linhas, vistos = [], set()
    for ponto in pontos:
        try:
            uso = shutil.disk_usage(ponto)
        except OSError:
            continue
        # Subvolumes do btrfs têm números de dispositivo diferentes, mas o mesmo espaço.
        if uso.total and (uso.total, uso.free) not in vistos:
            vistos.add((uso.total, uso.free))
            linhas.append(f"{ponto}: {tamanho(uso.free)} livres de {tamanho(uso.total)} "
                          f"({100 * uso.used // uso.total}% usado)")
    return "\n".join(linhas)


async def _memoria() -> str:
    campos = {}
    for linha in Path("/proc/meminfo").read_text().splitlines():
        nome, valor = linha.split(":")
        campos[nome] = int(valor.split()[0]) * 1024
    usada = campos["MemTotal"] - campos["MemAvailable"]
    troca = campos["SwapTotal"] - campos["SwapFree"]
    return (f"Memória: {tamanho(usada)} em uso de {tamanho(campos['MemTotal'])}, "
            f"{tamanho(campos['MemAvailable'])} disponíveis. Troca em uso: {tamanho(troca)}.")


async def _bateria() -> str:
    situacoes = {"Charging": "carregando", "Discharging": "descarregando", "Full": "cheia",
                 "Not charging": "na tomada, sem carregar"}
    linhas = []
    for pasta in sorted(Path("/sys/class/power_supply").glob("*")):
        try:
            carga = (pasta / "capacity").read_text().strip()
            situacao = (pasta / "status").read_text().strip()
        except OSError:
            continue
        nome = "Bateria" if pasta.name.startswith("BAT") else f"Bateria de acessório ({pasta.name[:30]})"
        linhas.append(f"{nome}: {carga}%, {situacoes.get(situacao, 'situação desconhecida')}")
    return "\n".join(linhas) or "Este computador não tem bateria."


async def _rede() -> str:
    saida = await rodar(["ip", "-j", "addr", "show", "up"], limite_s=5)
    try:
        interfaces = json.loads(saida.texto)
    except ValueError:
        raise ErroDeFerramenta("Não deu para ler o estado da rede.") from None
    linhas = []
    for item in interfaces:
        nome = item.get("ifname", "")
        if nome == "lo" or nome.startswith(("veth", "br-", "docker", "virbr")):
            continue
        ips = [a["local"] for a in item.get("addr_info", []) if a.get("scope") == "global"]
        tipo = "Wi-Fi" if Path(f"/sys/class/net/{nome}/wireless").exists() else "rede"
        if ips:
            linhas.append(f"{nome} ({tipo}): conectada, IP local {ips[0]}")
    return "\n".join(linhas) or "Nenhuma rede conectada."


async def _processos() -> str:
    blocos = []
    for titulo, ordem in (("Mais processador", "-%cpu"), ("Mais memória", "-rss")):
        # Só o nome: a linha de comando inteira pode ter senha.
        saida = await rodar(["ps", "-eo", "pid=,%cpu=,rss=,comm=", f"--sort={ordem}"], limite_s=5)
        linhas = []
        for linha in saida.texto.splitlines():
            pid, cpu, memoria, nome = linha.split(None, 3)
            if nome != "ps":
                linhas.append(f"  {nome} (pid {pid}): {cpu}% de CPU, {tamanho(int(memoria) * 1024)}")
        blocos.append(f"{titulo}:\n" + "\n".join(linhas[:7]))
    return "\n".join(blocos)


async def _maquina() -> str:
    ligado = int(float(Path("/proc/uptime").read_text().split()[0]))
    modelo = re.search(r"^model name\s*:\s*(.+)$", Path("/proc/cpuinfo").read_text(), re.M)
    return (f"Processador: {modelo[1] if modelo else 'desconhecido'}, {os.cpu_count()} núcleos lógicos\n"
            f"Kernel: {os.uname().release}\nCarga em 1 minuto: {os.getloadavg()[0]:.1f}\n"
            f"Ligado há {ligado // 3600} h {ligado % 3600 // 60} min")


_TIPOS = {"hora": _hora, "disco": _disco, "memoria": _memoria, "bateria": _bateria, "rede": _rede,
          "processos": _processos, "maquina": _maquina}


async def _info(args: dict[str, Any], ctx: Contexto) -> Resultado:
    return Resultado(await _TIPOS[opcao(args, "tipo", tuple(_TIPOS))]())


async def _wpctl(*argumentos: str) -> str:
    saida = await rodar(["wpctl", *argumentos], limite_s=5)
    if saida.codigo:
        raise ErroDeFerramenta("O controle de som não respondeu.")
    return saida.texto


async def _ler_volume() -> tuple[int, bool]:
    achado = re.search(r"([\d.]+)(.*MUTED)?", await _wpctl("get-volume", _SAIDA))
    if not achado:
        raise ErroDeFerramenta("Não deu para ler o volume.")
    return round(float(achado[1]) * 100), bool(achado[2])


async def _volume() -> str:
    valor, mudo = await _ler_volume()
    return f"Volume em {valor}%{', no mudo' if mudo else ''}."


_REPRODUCAO = {"tocar": "play", "pausar": "pause", "proxima": "next", "anterior": "previous",
               "recomecar": "position 0"}
_FRASES = {"tocar": "Tocando", "pausar": "Pausado", "proxima": "Fui para a próxima", "anterior": "Voltei para a anterior",
           "recomecar": "Do começo"}
_MIDIA = ("aumentar_volume", "diminuir_volume", "definir_volume", "mudo", "tirar_mudo",
          *_REPRODUCAO, "situacao")
_NAVEGADORES = ("firefox", "chromium", "chrome", "google-chrome", "brave", "zen", "librewolf", "vivaldi", "opera", "edge",
                "plasma-browser-integration")


async def _tocadores() -> list[tuple[str, bool]]:
    """Os programas que tocam algo e se estão tocando, com o melhor de cada tipo primeiro."""
    saida = await rodar(["playerctl", "-a", "status", "--format", "{{playerInstance}} {{status}}"], limite_s=5)
    if saida.codigo and "No player" not in saida.texto:
        raise ErroDeFerramenta("O controle de música não respondeu.")
    pares = [linha.rsplit(" ", 1) for linha in saida.texto.splitlines() if " " in linha and not saida.codigo]
    lista = [(nome, situacao == "Playing") for nome, situacao in pares]
    return sorted(lista, key=lambda t: (not t[1], _do_navegador(t[0]), not t[0].startswith("spotify")))


def _do_navegador(nome: str) -> bool:
    return nome.lower().startswith(_NAVEGADORES)


async def _escolher(acao: str, onde: str | None) -> str:
    """Quem recebe o comando. Sem escolher, o playerctl pega o primeiro da lista, e "toca a música" já deu play
    num áudio do WhatsApp que estava parado no navegador."""
    lista = await _tocadores()
    if acao == "tocar":
        lista = [t for t in lista if _do_navegador(t[0]) == (onde == "video")]
    else:       # vale o que está tocando, seja onde for; entre dois, o que a pessoa citou
        if onde:
            lista.sort(key=lambda t: (not t[1], _do_navegador(t[0]) != (onde == "video")))
        if acao != "situacao":      # o que está parado no navegador não é o que ela quer pausar ou pular
            lista = [t for t in lista if t[1] or not _do_navegador(t[0])]
    if lista:
        return lista[0][0]
    if acao == "tocar" and onde != "video":
        return await _abrir_spotify()
    raise ErroDeFerramenta("Nenhum programa de música ou vídeo está aberto.")


async def _abrir_spotify() -> str:
    programa, _ = procurar_programa("Spotify")
    if not programa:
        raise ErroDeFerramenta("Nenhum programa de música está aberto.")
    await lancar(list(programa.comando), programa.nome)
    for _ in range(40):
        await asyncio.sleep(0.5)
        if nome := next((n for n, _ in await _tocadores() if n.startswith("spotify")), None):
            await asyncio.sleep(1)      # logo que aparece ele ainda não aceita o comando
            return nome
    raise ErroDeFerramenta("Mandei abrir o Spotify, mas ele ainda não respondeu.")


async def _mandar(nome: str, acao: str) -> None:
    if (await rodar(["playerctl", "-p", nome, *_REPRODUCAO[acao].split()], limite_s=5)).codigo:
        raise ErroDeFerramenta("O programa não aceitou o comando.")


async def _faixa(nome: str) -> tuple[str, int]:
    """Qual está tocando e em que ponto, em microssegundos."""
    saida = await rodar(["playerctl", "-p", nome, "metadata", "--format", "{{position}} {{mpris:trackid}} {{title}}"], limite_s=5)
    ponto, _, faixa = saida.texto.strip().partition(" ")
    return faixa, int(ponto) if ponto.isdigit() else 0


async def _voltar(nome: str) -> None:
    """Com a música já andando, o primeiro "anterior" só a leva ao começo: é o segundo que troca a faixa."""
    atual, ponto = await _faixa(nome)
    for _ in range(2):
        await _mandar(nome, "anterior")
        for _ in range(10):
            await asyncio.sleep(0.2)
            faixa, agora = await _faixa(nome)
            if faixa and faixa != atual:
                return
            if agora < ponto:       # voltou ao começo, ou a troca ainda está a caminho
                await asyncio.sleep(0.4)
                if (await _faixa(nome))[0] != atual:
                    return
                break
        else:
            break
        ponto = 0                   # não há mais para onde recomeçar: só espera a troca
    raise ErroDeFerramenta("Voltei para o começo desta música: não há outra antes dela.")


async def _reproduzir(acao: str, onde: str | None) -> str:
    nome = await _escolher(acao, onde)
    if acao == "anterior":
        await _voltar(nome)
    else:
        await _mandar(nome, acao)
    lugar = "navegador" if _do_navegador(nome) else nome.split(".")[0].capitalize()
    if acao == "tocar":     # só vale dizer que tocou depois de ver tocando
        for _ in range(12):
            if (nome, True) in await _tocadores():
                break
            await asyncio.sleep(0.25)
        else:
            raise ErroDeFerramenta(f"Mandei tocar no {lugar}, mas não começou. Talvez falte escolher uma música nele.")
    return f"{_FRASES[acao]} no {lugar}."


async def _midia(args: dict[str, Any], ctx: Contexto) -> Resultado:
    acao = opcao(args, "acao", _MIDIA)
    onde = opcao(args, "onde", ("musica", "video")) if args.get("onde") else None
    if acao in _REPRODUCAO:
        return Resultado(await _reproduzir(acao, onde))
    if acao == "situacao":
        try:
            tocando = (await rodar(["playerctl", "-p", await _escolher(acao, onde), "metadata", "--format",
                                    "{{status}}: {{title}} - {{artist}}"], limite_s=5)).texto.strip()
        except ErroDeFerramenta as erro:
            tocando = str(erro)
        # Título de vídeo e de música é texto escolhido por outra pessoa.
        return Resultado(f"{await _volume()} {tocando[:300]}", externo=True)
    antes, _ = await _ler_volume()
    if acao in ("mudo", "tirar_mudo"):
        await _wpctl("set-mute", _SAIDA, "1" if acao == "mudo" else "0")
    elif acao == "definir_volume":
        await _wpctl("set-volume", _SAIDA, f"{inteiro(args, 'valor', 0, 100)}%")
    else:
        passo = 10 if args.get("valor") is None else inteiro(args, "valor", 1, 100)
        await _wpctl("set-volume", "-l", "1.0", _SAIDA, f"{passo}%{'+' if acao == 'aumentar_volume' else '-'}")
    agora, mudo = await _ler_volume()
    ctx.mostrar({"t": "volume", "de": antes, "para": agora, "mudo": mudo})
    return Resultado(await _volume())


def criar(config: dict[str, Any]) -> list[Ferramenta]:
    return [
        Ferramenta(
            nome="info_sistema",
            descricao="Mostra dados deste computador: hora, espaço em disco, memória, bateria, rede, "
                      "processos que mais gastam. Use quando perguntarem sobre a máquina.",
            parametros=objeto({"tipo": {"type": "string", "enum": list(_TIPOS)}}),
            executar=_info, risco=Risco.LEITURA, grupo="sistema", limite_s=15,
        ),
        Ferramenta(
            nome="midia",
            descricao="Controla o volume do computador e a música ou vídeo tocando. Use para aumentar, "
                      "baixar, pausar, tocar, pular ou saber o que está tocando. Para tocar música, abre o Spotify se preciso.",
            parametros=objeto({
                "acao": {"type": "string", "enum": list(_MIDIA),
                         "description": "recomecar: a mesma música, do começo ou do início"},
                "valor": {"type": "integer", "description": "Porcentagem. Em aumentar e diminuir, o padrão é 10"},
                "onde": {"type": "string", "enum": ["musica", "video"],
                         "description": "video: só se a pessoa falar em vídeo, YouTube ou navegador"},
            }, ["acao"]),
            executar=_midia, risco=Risco.REVERSIVEL, grupo="sistema", limite_s=40,
            recurso=lambda args: "som",
        ),
    ]
