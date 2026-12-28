"""Baixa uma página pública sem deixar o pedido chegar à máquina nem à rede local.

O nome é resolvido uma vez por conexão, todos os IPs são conferidos e a conexão é feita direto no
IP conferido. Assim, trocar o DNS entre a conferência e a conexão não adianta. O TLS continua
sendo verificado com o nome do site, porque quem faz isso é o httpcore, com o nome da URL.
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
import ssl
import zlib
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import httpcore

from cerebro.contratos import ErroDeFerramenta

LIMITE_S = 10.0
LIMITE_BYTES = 3 * 1024 * 1024
LIMITE_REDIRECIONAMENTOS = 5
AGENTE = "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"

IP = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolvedor = Callable[[str, int], Awaitable[list[str]]]
Conector = Callable[..., Awaitable[httpcore.AsyncNetworkStream]]

# Faixas de IPv6 que carregam um IPv4 dentro ou que já foram usadas como endereço local.
_IPV6_RECUSADOS = tuple(ipaddress.ip_network(r) for r in (
    "::/96", "::ffff:0:0/96", "::ffff:0:0:0/96", "64:ff9b::/96", "64:ff9b:1::/48", "2001::/32",
    "2002::/16", "fc00::/7", "fe80::/10", "fec0::/10", "ff00::/8", "100::/64",
))


@dataclass(frozen=True)
class Pagina:
    url: str                    # a final, depois dos redirecionamentos
    tipo: str                   # "text/html"
    codificacao: str | None
    corpo: bytes
    cortada: bool


def redes_diretas() -> list[ipaddress.IPv4Network | ipaddress.IPv6Network]:
    """Redes em que a máquina está ligada. Com IPv6, os vizinhos têm endereço público."""
    redes: list[Any] = []
    try:
        for linha in Path("/proc/net/if_inet6").read_text().splitlines():
            bruto, _, prefixo, *_ = linha.split()
            endereco = ipaddress.IPv6Address(bytes.fromhex(bruto))
            redes.append(ipaddress.ip_network((endereco, int(prefixo, 16)), strict=False))
        for linha in Path("/proc/net/route").read_text().splitlines()[1:]:
            _, destino, saida, _, _, _, _, mascara, *_ = linha.split()
            if int(saida, 16) == 0:
                partes = [ipaddress.IPv4Address(bytes.fromhex(v)[::-1]) for v in (destino, mascara)]
                rede = ipaddress.ip_network(f"{partes[0]}/{partes[1]}", strict=False)
                if rede.prefixlen >= 8:  # menor que isso é rota de VPN para a internet toda
                    redes.append(rede)
    except (OSError, ValueError):
        pass
    return redes


def ip_publico(ip: IP, diretas: Iterable[Any] = ()) -> bool:
    if ip.version == 6 and (ip.scope_id or any(ip in rede for rede in _IPV6_RECUSADOS)):
        return False
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return False  # is_global já exclui privado, loopback, link-local e CGNAT
    return not any(ip.version == rede.version and ip in rede for rede in diretas)


async def _resolver(nome: str, porta: int) -> list[str]:
    achados = await asyncio.get_running_loop().getaddrinfo(nome, porta, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(item[4][0] for item in achados))


class _RedePublica(httpcore.AsyncNetworkBackend):
    def __init__(self, resolvedor: Resolvedor, conector: Conector | None) -> None:
        self._resolvedor = resolvedor
        self._conector = conector or httpcore.AnyIOBackend().connect_tcp

    async def connect_tcp(self, host: str, port: int, timeout: float | None = None,
                          local_address: str | None = None,
                          socket_options: Any = None) -> httpcore.AsyncNetworkStream:
        try:
            ips = [ipaddress.ip_address(ip) for ip in await self._resolvedor(host.strip("[]"), port)]
        except (OSError, UnicodeError):
            raise ErroDeFerramenta(f"Não encontrei o site {host}.") from None
        diretas = redes_diretas()
        if not ips or not all(ip_publico(ip, diretas) for ip in ips):
            raise ErroDeFerramenta(
                f"Recusado: {host} aponta para esta máquina ou para a rede local. Só leio sites públicos."
            )
        ips.sort(key=lambda ip: ip.version)
        for posicao, ip in enumerate(ips):
            try:
                return await self._conector(str(ip), port, timeout=timeout,
                                            local_address=local_address,
                                            socket_options=socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                if posicao == len(ips) - 1:
                    raise
        raise AssertionError("inalcançável")

    async def connect_unix_socket(self, *_: Any, **__: Any) -> httpcore.AsyncNetworkStream:
        raise ErroDeFerramenta("Só leio páginas http e https.")

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


def conferir_url(url: str) -> str:
    """Valida e devolve a URL em ASCII, sem o fragmento."""
    try:
        partes = urlsplit(url.strip())
        porta = partes.port
    except ValueError:
        raise ErroDeFerramenta("Endereço inválido.") from None
    if partes.scheme not in ("http", "https") or not partes.hostname:
        raise ErroDeFerramenta("Só leio páginas http e https, com o endereço completo.")
    if partes.username is not None or partes.password is not None:
        raise ErroDeFerramenta("Recusado: o endereço tem usuário ou senha dentro dele.")
    try:
        nome = partes.hostname
        if ":" not in nome:
            nome = nome if nome.isascii() else nome.encode("idna").decode()
    except UnicodeError:
        raise ErroDeFerramenta("Endereço inválido.") from None
    rede = f"[{nome}]" if ":" in nome else nome
    if porta is not None:
        rede += f":{porta}"
    caminho = quote(partes.path or "/", safe="/%:@!$&'()*+,;=~-._")
    consulta = quote(partes.query, safe="/%:@!$&'()*+,;=~-._?")
    return f"{partes.scheme}://{rede}{caminho}" + (f"?{consulta}" if consulta else "")


async def _corpo(resposta: httpcore.Response, compactado: bool) -> tuple[bytes, bool]:
    """Lê até o limite, contado depois de descompactar. Uma bomba de zip para no limite também."""
    corpo = bytearray()
    zip_ = zlib.decompressobj(wbits=47) if compactado else None
    async for bloco in resposta.aiter_stream():
        falta = LIMITE_BYTES - len(corpo) + 1
        corpo += zip_.decompress(bloco, falta) if zip_ else bloco[:falta]
        if len(corpo) > LIMITE_BYTES:
            return bytes(corpo[:LIMITE_BYTES]), True
    return bytes(corpo), False


async def baixar(
    url: str,
    *,
    resolvedor: Resolvedor = _resolver,
    conector: Conector | None = None,
    tls: ssl.SSLContext | None = None,
    limite_s: float = LIMITE_S,
) -> Pagina:
    """`resolvedor`, `conector` e `tls` existem para os testes simularem a internet."""
    try:
        async with asyncio.timeout(limite_s):
            return await _baixar(url, _RedePublica(resolvedor, conector),
                                 tls or ssl.create_default_context())
    except TimeoutError:
        raise ErroDeFerramenta(f"O site não respondeu em {limite_s:.0f} segundos.") from None
    except ssl.SSLError:
        raise ErroDeFerramenta("O certificado do site não é válido.") from None
    except (httpcore.NetworkError, httpcore.TimeoutException, httpcore.ProtocolError) as erro:
        if "CERTIFICATE" in str(erro).upper():
            raise ErroDeFerramenta("O certificado do site não é válido.") from None
        raise ErroDeFerramenta("Não consegui conectar ao site.") from None
    except zlib.error:
        raise ErroDeFerramenta("O site mandou uma resposta estragada.") from None


async def _baixar(url: str, rede: _RedePublica, tls: ssl.SSLContext) -> Pagina:
    atual = conferir_url(url)
    cabecalhos = {
        "Host": "",
        "User-Agent": AGENTE,
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.5",
        "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.6",
        "Accept-Encoding": "gzip",
        "Connection": "close",
    }
    for _ in range(LIMITE_REDIRECIONAMENTOS + 1):
        cabecalhos["Host"] = urlsplit(atual).netloc
        # Uma conexão por pedido: nada é reaproveitado sem passar pela conferência do IP.
        async with (
            httpcore.AsyncConnectionPool(ssl_context=tls, network_backend=rede, retries=0) as pool,
            pool.stream("GET", atual, headers=cabecalhos) as resposta,
        ):
            campos = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in resposta.headers}
            if resposta.status in (301, 302, 303, 307, 308) and campos.get("location"):
                atual = conferir_url(urljoin(atual, campos["location"]))
                continue
            if resposta.status >= 400:
                raise ErroDeFerramenta(
                    f"O site respondeu com erro {resposta.status}. "
                    "Tente outra página ou ofereça abrir esta no navegador.")
            codificacao = campos.get("content-encoding", "identity").strip().lower()
            if codificacao not in ("identity", "gzip", "x-gzip", ""):
                raise ErroDeFerramenta("O site respondeu num formato que não sei ler.")
            tipo, _, resto = campos.get("content-type", "text/html").partition(";")
            tipo = tipo.strip().lower()
            if not (tipo.startswith("text/") or tipo in (
                    "application/xhtml+xml", "application/json", "application/xml", "application/ld+json")):
                raise ErroDeFerramenta(
                    f"Isto não é uma página de texto ({tipo}). Ofereça abrir no navegador.")
            achado = resto.lower().partition("charset=")[2].split(";")[0].strip(" \"'")
            corpo, cortada = await _corpo(resposta, codificacao in ("gzip", "x-gzip"))
            return Pagina(atual, tipo, achado or None, corpo, cortada)
    raise ErroDeFerramenta(f"O site redireciona mais de {LIMITE_REDIRECIONAMENTOS} vezes.")
