"""Pesquisa na internet e leitura de páginas."""

from __future__ import annotations

import asyncio
import codecs
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from cerebro.contratos import (
    Contexto, ErroDeFerramenta, Ferramenta, Fonte, PedidoConfirmacao, Resultado, Risco,
)

from . import rede
from .comum import cortar, objeto, texto, visivel
from .processos import rodar


@dataclass(frozen=True)
class Achado:
    titulo: str
    url: str
    trecho: str
    data: str = ""


@dataclass(frozen=True)
class Busca:
    achados: list[Achado]
    respostas: list[str]        # resposta direta do buscador, quando há


class Provedor(Protocol):
    """Quem faz a pesquisa. Para trocar, crie outro e registre em PROVEDORES."""

    async def buscar(self, consulta: str, quantidade: int, recentes: bool) -> Busca: ...


SEARXNG_PROPRIO = "http://127.0.0.1:18780"
CONTEINER = "sputnik-searxng"
LIGAR_ATE_S = 30


class SearXNG:
    """Instância própria, na mesma máquina. Veja sistema/searxng/."""

    def __init__(self, config: dict[str, Any]) -> None:
        self._url = str(config.get("searxng_url") or SEARXNG_PROPRIO).rstrip("/")
        self._ligando = asyncio.Lock()

    async def _ligar(self, cliente: httpx.AsyncClient) -> bool:
        """Um `docker stop` deixa o contêiner desligado até alguém ligar. Liga o nosso, e só ele: um endereço
        escolhido pela pessoa não é da nossa conta."""
        if self._url != SEARXNG_PROPRIO:
            return False
        async with self._ligando:       # duas pesquisas ao mesmo tempo ligam uma vez só
            try:
                if (await rodar(["docker", "start", CONTEINER], limite_s=20)).codigo != 0:
                    return False
            except OSError:             # sem Docker
                return False
            prazo = asyncio.get_running_loop().time() + LIGAR_ATE_S
            while asyncio.get_running_loop().time() < prazo:
                try:
                    if (await cliente.get(f"{self._url}/healthz", timeout=3)).is_success:
                        return True
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.5)
        return False

    async def buscar(self, consulta: str, quantidade: int, recentes: bool) -> Busca:
        parametros = {"q": consulta, "format": "json", "language": "pt-BR", "categories": "general"}
        if recentes:
            parametros["time_range"] = "week"
        try:
            async with httpx.AsyncClient(timeout=15, trust_env=False) as cliente:
                try:
                    resposta = await cliente.get(f"{self._url}/search", params=parametros)
                except httpx.ConnectError:
                    if not await self._ligar(cliente):
                        raise
                    resposta = await cliente.get(f"{self._url}/search", params=parametros)
                resposta.raise_for_status()
                dados = resposta.json()
        except httpx.ConnectError:
            raise ErroDeFerramenta(
                "O serviço de pesquisa está parado. Avise que é preciso ligar o SearXNG.") from None
        except httpx.TimeoutException:
            raise ErroDeFerramenta("A pesquisa demorou demais. Tente de novo.") from None
        except (httpx.HTTPError, ValueError):
            raise ErroDeFerramenta("O serviço de pesquisa respondeu com erro.") from None
        achados = [
            Achado(str(r.get("title") or r["url"]).strip(), r["url"],
                   " ".join(str(r.get("content") or "").split()),
                   str(r.get("publishedDate") or "")[:10])
            for r in dados.get("results", [])
            if isinstance(r.get("url"), str) and urlsplit(r["url"]).scheme in ("http", "https")
        ]
        if not achados and dados.get("unresponsive_engines"):
            raise ErroDeFerramenta(
                "Os buscadores não responderam. Pode ser falta de internet ou bloqueio passageiro.")
        respostas = [str(r.get("answer") if isinstance(r, dict) else r)
                     for r in dados.get("answers", [])]
        return Busca(achados[:quantidade], [r for r in respostas if r and r != "None"][:2])


PROVEDORES = {"searxng": SearXNG}


def _chave(url: str) -> tuple[str, str]:
    """Para comparar endereços: http ou https, com ou sem barra no fim, dá na mesma."""
    try:
        limpa = rede.conferir_url(url if "://" in url else f"https://{url}")
    except ErroDeFerramenta:
        return "", url
    partes = urlsplit(limpa)
    return partes.netloc.lower(), partes.path.rstrip("/") + "?" + partes.query


def mesma_url(url: str, conhecidas: Any) -> bool:
    chave = _chave(url)
    return any(_chave(outra) == chave for outra in conhecidas)


def _agora() -> str:
    return datetime.now().astimezone().strftime("%d/%m/%Y %H:%M")


def _decodificar(pagina: rede.Pagina) -> str | bytes:
    """Sem codificação declarada, devolve os bytes para o trafilatura descobrir."""
    try:
        codecs.lookup(pagina.codificacao or "")
        return pagina.corpo.decode(pagina.codificacao or "", "replace")
    except (LookupError, ValueError):
        return pagina.corpo


def _extrair(pagina: rede.Pagina) -> tuple[str, str, str]:
    """Título, texto e data de publicação. Pesado: roda fora do laço."""
    conteudo = _decodificar(pagina)
    if "html" not in pagina.tipo:
        bruto = conteudo if isinstance(conteudo, str) else conteudo.decode("utf-8", "replace")
        return "", bruto.strip(), ""
    import trafilatura  # demora a carregar
    documento = trafilatura.bare_extraction(
        conteudo, url=pagina.url, include_comments=False, include_tables=True, favor_recall=True,
        with_metadata=True)
    if documento is None:
        return "", "", ""
    return documento.title or "", (documento.text or "").strip(), documento.date or ""


def criar(config: dict[str, Any]) -> list[Ferramenta]:
    nome = config.get("provedor", "searxng")
    if nome not in PROVEDORES:
        raise ValueError(f"Provedor de pesquisa desconhecido: {nome}")
    provedor: Provedor = PROVEDORES[nome](config)
    maximo_pagina = int(config.get("max_texto_pagina", 5500))
    mostradas: OrderedDict[str, None] = OrderedDict()   # endereços que a pesquisa devolveu

    async def pesquisar(args: dict[str, Any], ctx: Contexto) -> Resultado:
        consulta = " ".join(texto(args, "consulta", 300).split())
        ctx.informar(f"Pesquisando: {consulta[:60]}", None)
        busca = await provedor.buscar(consulta, 6, args.get("recentes") is True)
        if not busca.achados and not busca.respostas:
            return Resultado("Nada encontrado. Tente outras palavras.", externo=True)
        for achado in busca.achados:
            mostradas[achado.url] = None
            mostradas.move_to_end(achado.url)
        while len(mostradas) > 500:
            mostradas.popitem(last=False)
        linhas = [f"Resultados para \"{consulta}\", em {_agora()}:"]
        linhas += [f"Resposta direta: {r[:400]}" for r in busca.respostas]
        for numero, achado in enumerate(busca.achados, 1):
            data = f" ({achado.data})" if achado.data else ""
            linhas.append(f"{numero}. {achado.titulo[:150]}{data}\n   {achado.url}\n   {achado.trecho[:350]}")
        linhas.append("Os trechos podem estar velhos. Para dado atual, use ler_pagina em 2 ou 3 deles.")
        return Resultado("\n".join(linhas), externo=True,
                         fontes=tuple(Fonte(a.titulo[:150], a.url) for a in busca.achados))

    async def ler_pagina(args: dict[str, Any], ctx: Contexto) -> Resultado:
        url = rede.conferir_url(texto(args, "url", 4096))
        # Uma página pode mandar o modelo pôr dados da conversa num endereço e "ler" esse endereço.
        if ctx.externo and not mesma_url(url, ctx.urls_do_usuario) and not mesma_url(url, mostradas):
            aceito = await ctx.confirmar(PedidoConfirmacao(
                Risco.MUDA, "Acessar um endereço que não veio de você nem da pesquisa", visivel(url)))
            if not aceito:
                raise ErroDeFerramenta("A pessoa não autorizou ler esse endereço.")
        site = urlsplit(url).hostname
        ctx.informar(f"Lendo {site}", None)
        pagina = await rede.baixar(url)
        titulo, conteudo, publicada = await asyncio.to_thread(_extrair, pagina)
        curta = len(conteudo) < 80 or (len(conteudo) < 400 and "javascript" in conteudo.lower())
        if curta and "html" in pagina.tipo:
            raise ErroDeFerramenta(
                "A página não tem texto legível, provavelmente só funciona no navegador. "
                "Use outra fonte ou ofereça abrir para a pessoa.")
        titulo = " ".join(titulo.split())[:200] or site or pagina.url
        cabeca = f"Título: {titulo}\nEndereço: {pagina.url}\nLida em: {_agora()}"
        if publicada:
            cabeca += f"\nData que a página declara (pode não ser a da última atualização): {publicada}"
        if pagina.cortada:
            cabeca += "\nA página passa de 3 MB: só o começo foi lido."
        return Resultado(f"{cabeca}\n\n{cortar(conteudo, maximo_pagina)}", externo=True,
                         fontes=(Fonte(titulo, pagina.url),))

    return [
        Ferramenta(
            nome="pesquisar",
            descricao="Pesquisa na internet. Use para notícia, preço, cotação, clima, fato atual ou algo que você não sabe.",
            parametros=objeto({
                "consulta": {"type": "string", "description": "O que buscar, em poucas palavras. Sem dados pessoais."},
                "recentes": {"type": "boolean", "description": "true para só a última semana"},
            }, ["consulta"]),
            executar=pesquisar, risco=Risco.LEITURA, grupo="internet", limite_s=25,
        ),
        Ferramenta(
            nome="ler_pagina",
            descricao="Lê o texto de uma página. Use depois de pesquisar, ou quando a pessoa der um endereço.",
            parametros=objeto({"url": {"type": "string", "description": "Endereço completo, com https://"}}),
            executar=ler_pagina, risco=Risco.LEITURA, grupo="internet", limite_s=90,
        ),
    ]
