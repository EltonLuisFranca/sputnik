"""Roda programas sem shell, num grupo próprio, com limite de tempo e de saída."""

from __future__ import annotations

import asyncio
import os
import re
import signal
import uuid
from dataclasses import dataclass
from pathlib import Path

from cerebro.contratos import ErroDeFerramenta

MARCA = "SPUTNIK_COMANDO"
ESPERA_TERMINO_S = 2.0
_SENSIVEL = re.compile(r"TOKEN|SECRET|SEGREDO|PASSW|SENHA|API_?KEY|CREDENTIAL|PRIVATE", re.I)


@dataclass
class Saida:
    codigo: int
    texto: str
    cortada: bool = False
    estourou: bool = False
    restos: bool = False  # deixou processos no fundo, que foram encerrados


class _Coletor:
    """Guarda o começo e o fim da saída. O meio é lido e jogado fora, para o programa não travar."""

    def __init__(self, limite: int) -> None:
        self.metade = max(1, limite // 2)
        self.inicio = bytearray()
        self.fim = bytearray()
        self.total = 0

    async def ler(self, fluxo: asyncio.StreamReader) -> None:
        while bloco := await fluxo.read(65536):
            self.total += len(bloco)
            falta = self.metade - len(self.inicio)
            if falta > 0:
                self.inicio += bloco[:falta]
                bloco = bloco[falta:]
            self.fim += bloco
            if len(self.fim) > self.metade:
                del self.fim[: -self.metade]

    @property
    def cortada(self) -> bool:
        return self.total > len(self.inicio) + len(self.fim)

    def texto(self) -> str:
        inicio = self.inicio.decode("utf-8", "replace")
        fim = self.fim.decode("utf-8", "replace")
        if not self.cortada:
            return (self.inicio + self.fim).decode("utf-8", "replace")
        fora = self.total - len(self.inicio) - len(self.fim)
        return f"{inicio}\n[saída cortada: {fora} bytes omitidos aqui]\n{fim}"


def ambiente(marca: str = "") -> dict[str, str]:
    """O ambiente do cérebro, sem segredos e sem nada que abra paginador ou pergunte."""
    limpo = {
        chave: valor
        for chave, valor in os.environ.items()
        if not _SENSIVEL.search(chave) and chave not in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME")
    }
    limpo |= {"PAGER": "cat", "GIT_PAGER": "cat", "SYSTEMD_PAGER": "", "GIT_TERMINAL_PROMPT": "0",
              "TERM": "dumb", "NO_COLOR": "1"}
    if marca:
        limpo[MARCA] = marca
    return limpo


def _marcados(marca: str) -> list[int]:
    """Processos que herdaram a marca, inclusive os que saíram do grupo com setsid."""
    alvo = f"{MARCA}={marca}".encode()
    achados = []
    for pasta in Path("/proc").iterdir():
        if pasta.name.isdigit():
            try:
                if alvo in (pasta / "environ").read_bytes().split(b"\0"):
                    achados.append(int(pasta.name))
            except OSError:
                pass
    return achados


def _sinal(grupo: int, marca: str, sinal: int) -> bool:
    """Manda o sinal ao grupo e aos que escaparam dele. Diz se ainda havia alguém."""
    havia = False
    try:
        os.killpg(grupo, sinal)
        havia = True
    except (ProcessLookupError, PermissionError):
        pass
    for pid in _marcados(marca):
        try:
            os.kill(pid, sinal)
            havia = True
        except (ProcessLookupError, PermissionError):
            pass
    return havia


async def encerrar(processo: asyncio.subprocess.Process, marca: str) -> None:
    """Pede para terminar e, se não adiantar, força. Vale para o grupo inteiro."""
    _sinal(processo.pid, marca, signal.SIGTERM)
    laco = asyncio.get_running_loop()
    prazo = laco.time() + ESPERA_TERMINO_S
    while laco.time() < prazo:
        if processo.returncode is not None and not _sinal(processo.pid, marca, 0):
            return
        await asyncio.sleep(0.05)
    # Repete: um processo pode ter criado outro entre a listagem e o sinal.
    for _ in range(20):
        if not _sinal(processo.pid, marca, signal.SIGKILL):
            break
        await asyncio.sleep(0.02)
    try:
        await asyncio.wait_for(_terminar(processo), ESPERA_TERMINO_S)
    except TimeoutError:
        pass  # preso no kernel (disco travado): morre assim que o kernel soltar


async def rodar(
    argumentos: list[str],
    *,
    pasta: str | None = None,
    entrada: str | None = None,
    limite_s: float = 10,
    limite_saida: int = 200_000,
    soltar: bool = False,
) -> Saida:
    """`soltar` é para programas que ficam no fundo de propósito, como o wl-copy: não captura a
    saída nem encerra o que sobrar quando o principal termina."""
    marca = uuid.uuid4().hex
    canal = asyncio.subprocess.DEVNULL if soltar else asyncio.subprocess.PIPE
    # Criar o processo não pode ser cancelado pela metade: ele ficaria sem dono.
    criacao = asyncio.ensure_future(asyncio.create_subprocess_exec(
        *argumentos,
        cwd=pasta,
        env=ambiente(marca),
        stdin=asyncio.subprocess.DEVNULL if entrada is None else asyncio.subprocess.PIPE,
        stdout=canal,
        stderr=asyncio.subprocess.DEVNULL if soltar else asyncio.subprocess.STDOUT,
        start_new_session=True,
    ))
    try:
        processo = await asyncio.shield(criacao)
    except asyncio.CancelledError:
        try:
            await encerrar(await criacao, marca)
        except OSError:
            pass
        raise
    except FileNotFoundError:
        raise ErroDeFerramenta(f"O programa '{argumentos[0]}' não está instalado.") from None
    except OSError as erro:
        raise ErroDeFerramenta(f"Não deu para rodar '{argumentos[0]}': {erro.strerror}.") from None

    coletor = _Coletor(limite_saida)

    async def acompanhar() -> None:
        leitura = None if soltar else asyncio.create_task(coletor.ler(processo.stdout))
        try:
            if entrada is not None:
                try:
                    processo.stdin.write(entrada.encode())
                    await processo.stdin.drain()
                except (BrokenPipeError, ConnectionResetError):
                    pass
                processo.stdin.close()
            await _terminar(processo)
            if leitura:
                # Um filho esquecido pode segurar a saída aberta depois que o principal acabou.
                await asyncio.wait({leitura}, timeout=0.5)
        finally:
            if leitura:
                leitura.cancel()

    estourou = restos = False
    try:
        async with asyncio.timeout(limite_s):
            await acompanhar()
    except TimeoutError:
        estourou = True
    finally:
        restos = not soltar and processo.returncode is not None and _sinal(processo.pid, marca, 0)
        if restos or processo.returncode is None:
            await asyncio.shield(asyncio.ensure_future(encerrar(processo, marca)))
    codigo = -1 if processo.returncode is None else processo.returncode
    return Saida(codigo, coletor.texto(), coletor.cortada, estourou, restos)


async def _terminar(processo: asyncio.subprocess.Process) -> None:
    # Não usa `Process.wait()`: conforme a versão do Python, ele só volta quando a saída fecha, e
    # um filho esquecido pode mantê-la aberta.
    while processo.returncode is None:
        await asyncio.sleep(0.02)
