"""Informações da máquina e controle de som e de reprodução."""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco

from .comum import inteiro, objeto, opcao, tamanho
from .processos import rodar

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


async def _tocador(*argumentos: str) -> str:
    saida = await rodar(["playerctl", *argumentos], limite_s=5)
    if saida.codigo:
        raise ErroDeFerramenta("Nenhum programa de música ou vídeo está aberto."
                               if "No player" in saida.texto else "O programa não aceitou o comando.")
    return saida.texto.strip()


_REPRODUCAO = {"tocar": ("play", "Tocando."), "pausar": ("pause", "Pausado."),
               "proxima": ("next", "Fui para a próxima."), "anterior": ("previous", "Voltei para a anterior.")}
_MIDIA = ("aumentar_volume", "diminuir_volume", "definir_volume", "mudo", "tirar_mudo",
          *_REPRODUCAO, "situacao")


async def _midia(args: dict[str, Any], ctx: Contexto) -> Resultado:
    acao = opcao(args, "acao", _MIDIA)
    if acao in _REPRODUCAO:
        comando, frase = _REPRODUCAO[acao]
        await _tocador(comando)
        return Resultado(frase)
    if acao == "situacao":
        try:
            tocando = await _tocador("metadata", "--format", "{{status}}: {{title}} - {{artist}}")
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
                      "baixar, pausar, tocar, pular ou saber o que está tocando.",
            parametros=objeto({
                "acao": {"type": "string", "enum": list(_MIDIA)},
                "valor": {"type": "integer", "description": "Porcentagem. Em aumentar e diminuir, o padrão é 10"},
            }, ["acao"]),
            executar=_midia, risco=Risco.REVERSIVEL, grupo="sistema", limite_s=15,
            recurso=lambda args: "som",
        ),
    ]
