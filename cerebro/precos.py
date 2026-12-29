"""Vigia preços: confere cada produto uma vez por dia e avisa, sem som, quando baixa."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import statistics
import time
from collections.abc import Awaitable, Callable
from html import unescape
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco
from cerebro.ferramentas import rede
from cerebro.ferramentas.comum import objeto, opcao, texto, visivel
from cerebro.ferramentas.programas import simples
from cerebro.nucleo.tarefas import gravar_privado

log = logging.getLogger("sputnik.precos")
INTERVALO_S, PRIMEIRA_S, MAXIMO, LOJAS = 24 * 3600, 120, 20, 4
BAIXOU = 0.97           # avisa a partir de 3% de queda
_ACESSORIOS = {"capa", "capinha", "pelicula", "case", "cabo", "suporte", "compativel", "adaptador", "usado", "seminovo",
               "recondicionado", "peca", "pecas", "bateria", "carregador", "skin", "adesivo"}


def reais(v: float) -> str:
    return "R$ " + f"{v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def numero(v: Any) -> float | None:
    """"1.234,56", "1234.56" e 1234 são o mesmo tipo de preço."""
    t = re.sub(r"[^\d.,]", "", str(v))
    if re.search(r",\d{1,2}$", t):
        t = t.replace(".", "").replace(",", ".")
    elif re.search(r"^\d{1,3}(?:\.\d{3})+$", t):
        t = t.replace(".", "")
    else:
        t = t.replace(",", "")
    try:
        n = float(t)
    except ValueError:
        return None
    return n if 0 < n < 10_000_000 else None


def _produtos(dados: Any):
    if isinstance(dados, list):
        for d in dados:
            yield from _produtos(d)
    elif isinstance(dados, dict):
        tipo = dados.get("@type")
        if "Product" in (tipo if isinstance(tipo, list) else [tipo]) or "ProductGroup" == tipo:
            yield dados
        for chave in ("@graph", "mainEntity", "hasVariant"):
            yield from _produtos(dados.get(chave))


def _oferta(ofertas: Any) -> float | None:
    precos = []
    for o in ofertas if isinstance(ofertas, list) else [ofertas]:
        if isinstance(o, dict) and str(o.get("priceCurrency") or "BRL").upper() == "BRL" \
                and "OutOfStock" not in str(o.get("availability")):
            for v in (o.get("lowPrice"), o.get("price"), _oferta(o.get("offers")) if o.get("offers") else None):
                if v is not None and (n := numero(v)):
                    precos.append(n)
                    break
    return min(precos, default=None)


def preco_da_pagina(html: str) -> tuple[str, float] | None:
    """Nome e preço, dos dados que a loja publica para buscadores. Nunca adivinha pelo texto solto."""
    for bloco in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html, re.S | re.I):
        try:
            dados = json.loads(unescape(bloco.strip()) if "&quot;" in bloco else bloco.strip(), strict=False)
        except ValueError:
            continue
        for p in _produtos(dados):
            if preco := _oferta(p.get("offers")):
                return unescape(str(p.get("name") or ""))[:150], preco
    metas = {}
    for tag in re.findall(r"<meta\b[^>]*>", html, re.I):
        nome = re.search(r'(?:property|name|itemprop)=["\']([^"\']+)', tag, re.I)
        valor = re.search(r'content=["\']([^"\']*)', tag, re.I)
        if nome and valor:
            metas.setdefault(nome[1].lower(), unescape(valor[1]))
    moeda = metas.get("product:price:currency") or metas.get("og:price:currency") or metas.get("pricecurrency") or "BRL"
    for chave in ("product:price:amount", "og:price:amount", "price"):
        if moeda.upper() == "BRL" and (n := numero(metas.get(chave, ""))):
            return metas.get("og:title", "")[:150], n
    return None


async def consultar(url: str) -> tuple[str, float] | None:
    pagina = await rede.baixar(url)
    corpo = pagina.corpo.decode(pagina.codificacao or "utf-8", "replace")
    return await asyncio.to_thread(preco_da_pagina, corpo)


class Precos:
    """`avisar` recebe a frase pronta. `buscar` devolve endereços para uma consulta. `copiado` dá o último
    link que a pessoa copiou."""

    def __init__(self, arquivo: Path, *, avisar: Callable[[str], None], buscar: Callable[[str], Awaitable[list[str]]],
                 copiado: Callable[[], str | None], consultar: Callable[[str], Awaitable[Any]] = consultar) -> None:
        self._arquivo, self._avisar, self._buscar = arquivo, avisar, buscar
        self._copiado, self._consultar = copiado, consultar
        self._itens: list[dict[str, Any]] = []
        self._rodando: asyncio.Task | None = None

    async def iniciar(self) -> None:
        try:
            self._itens = [i for i in json.loads(self._arquivo.read_text("utf-8")) if i["links"] and i["preco"] > 0]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError):
            log.warning("lista de preços ilegível: começando do zero")
        self._rodando = asyncio.create_task(self._rotina())

    async def encerrar(self) -> None:
        if self._rodando:
            self._rodando.cancel()
            await asyncio.gather(self._rodando, return_exceptions=True)

    def _gravar(self) -> None:
        try:
            gravar_privado(self._arquivo, json.dumps(self._itens, ensure_ascii=False))
        except OSError as e:
            log.error("não deu para guardar os preços: %s", type(e).__name__)

    async def _rotina(self) -> None:
        await asyncio.sleep(PRIMEIRA_S)
        while True:
            for item in [i for i in self._itens if time.time() - i["visto"] >= INTERVALO_S]:
                try:
                    if frase := await self._conferir(item):
                        self._avisar(frase)
                except Exception as e:
                    log.error("não deu para conferir um preço: %s", type(e).__name__)
                await asyncio.sleep(5)
            await asyncio.sleep(600)

    async def _precos(self, links: list[str]) -> list[tuple[str, str, float]]:
        async def um(url: str) -> tuple[str, str, float] | None:
            try:
                achado = await self._consultar(url)
            except (ErroDeFerramenta, LookupError, ValueError):
                return None
            return (url, *achado) if achado else None
        return [r for r in await asyncio.gather(*map(um, links)) if r]

    async def _conferir(self, item: dict[str, Any]) -> str | None:
        """Atualiza e devolve o aviso, se for o caso."""
        item["visto"] = time.time()
        achados = await self._precos(item["links"])
        item["falhas"] = 0 if achados else item.get("falhas", 0) + 1
        frase = None
        if achados:
            url, _, preco = min(achados, key=lambda a: a[2])
            item["preco"], item["melhor"] = preco, url
            item["menor"] = min(item["menor"], preco)
            alvo = item.get("alvo")
            chegou = alvo and preco <= alvo and item["avisado"] > alvo
            if chegou or preco <= item["avisado"] * BAIXOU:
                antes, item["avisado"] = item["avisado"], preco
                frase = f"{item['nome']} baixou de {reais(antes)} para {reais(preco)} em {urlsplit(url).hostname}."
                item["novidade"] = frase
            elif preco > item["avisado"]:
                item["avisado"] = preco         # subiu: a próxima queda conta daqui
        elif item["falhas"] == 3:
            frase = f"Há três dias não consigo ver o preço de {item['nome']}."
        self._gravar()
        return frase

    def novidades(self) -> list[str]:
        """Para o resumo do dia. Contada uma vez só."""
        ditas = [i.pop("novidade") for i in self._itens if i.get("novidade")]
        if ditas:
            self._gravar()
        return ditas

    async def _achar_lojas(self, produto: str) -> list[tuple[str, str, float]]:
        links = await self._buscar(f"{produto} comprar preço loja")
        querem = {p for p in re.findall(r"\w+", simples(produto)) if len(p) > 1 or p.isdigit()}
        certos = []
        for url, nome, preco in await self._precos(links[:12]):
            tem = set(re.findall(r"\w+", simples(nome)))
            colado = "".join(re.findall(r"\w+", simples(nome)))
            if all(p in tem or p in colado for p in querem) and not (tem & _ACESSORIOS) - querem:
                certos.append((url, nome, preco))
        if len(certos) > 2:         # preço muito abaixo dos outros é outro produto
            meio = statistics.median(c[2] for c in certos)
            certos = [c for c in certos if c[2] >= meio * 0.5]
        return sorted(certos, key=lambda c: c[2])[:LOJAS]

    def _achar(self, produto: str) -> dict[str, Any]:
        palavras = re.findall(r"\w+", simples(produto))
        notas = [(sum(p in simples(i["nome"] + " " + i["pedido"]) for p in palavras), i) for i in self._itens]
        nota, item = max(notas, key=lambda n: n[0], default=(0, None))
        if not nota:
            nomes = ", ".join(i["nome"] for i in self._itens) or "nenhum"
            raise ErroDeFerramenta(f"Não estou vigiando isso. Vigiados: {nomes}.")
        return item

    async def _usar(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        acao = opcao(args, "acao", ("vigiar", "listar", "conferir", "parar"))
        produto = texto(args, "produto", 200, padrao="").strip()
        if acao == "listar":
            linhas = [f"- {i['nome']}: {reais(i['preco'])}, menor visto {reais(i['menor'])}"
                      + (f", avisar em {reais(i['alvo'])}" if i.get("alvo") else "") for i in self._itens]
            return Resultado("\n".join(linhas) or "Nenhum preço sendo vigiado.", externo=bool(linhas))
        if acao == "parar":
            item = self._achar(produto)
            self._itens.remove(item)
            self._gravar()
            return Resultado(f"Parei de vigiar {item['nome']}.", externo=True)
        if acao == "conferir":
            item = self._achar(produto)
            await self._conferir(item)
            return Resultado(f"{item['nome']}: {reais(item['preco'])} agora, menor visto {reais(item['menor'])}.", externo=True)
        return await self._vigiar(produto, texto(args, "link", 4096, padrao="").strip(), args.get("alvo"), ctx)

    async def _vigiar(self, produto: str, link: str, alvo: Any, ctx: Contexto) -> Resultado:
        if len(self._itens) >= MAXIMO:
            raise ErroDeFerramenta(f"Já são {MAXIMO} produtos vigiados. Pare algum antes.")
        if link.lower() == "copiado":
            link = self._copiado() or ""
            if not link:
                raise ErroDeFerramenta("Não há nenhum link copiado hoje.")
        ctx.informar("Procurando o preço", None)
        if link:
            achados = await self._precos([rede.conferir_url(link)])
            if not achados:
                raise ErroDeFerramenta("Essa loja não deixa ver o preço. Peça o link de outra loja.")
        elif produto:
            achados = await self._achar_lojas(produto)
            if not achados:
                raise ErroDeFerramenta(f"Não achei uma loja que mostre o preço de {produto[:80]}. Peça para a pessoa copiar o "
                                       "link do produto e use link \"copiado\".")
        else:
            raise ErroDeFerramenta("Falta o produto ou o link.")
        url, nome, preco = achados[0]
        item = {"nome": visivel(nome or produto)[:90], "pedido": produto, "links": [a[0] for a in achados], "melhor": url,
                "preco": preco, "menor": preco, "avisado": preco, "visto": time.time(),
                "alvo": numero(alvo) if alvo else None}
        self._itens = [i for i in self._itens if i["links"] != item["links"]] + [item]
        self._gravar()
        lojas = "; ".join(f"{urlsplit(u).hostname} {reais(p)}" for u, _, p in achados)
        quando = f"chegar a {reais(item['alvo'])} ou cair 3%" if item["alvo"] else "cair 3% ou mais"
        return Resultado(f"Vigiando {item['nome']}. Preços agora: {lojas}. Confiro uma vez por dia e aviso no card, sem "
                         f"som, quando {quando}. Diga à pessoa qual produto foi achado, para ela conferir.", externo=True)

    def ferramentas(self) -> list[Ferramenta]:
        return [Ferramenta(
            nome="vigiar_preco",
            descricao="Acompanha o preço de um produto todo dia e avisa quando baixar. Use quando a pessoa pedir para "
                      "vigiar, acompanhar ou avisar sobre um preço.",
            parametros=objeto({
                "acao": {"type": "string", "enum": ["vigiar", "listar", "conferir", "parar"]},
                "produto": {"type": "string", "description": "Nome e modelo, como a pessoa disse"},
                "link": {"type": "string", "description": "Endereço do produto, se ela deu. \"copiado\": o link que ela copiou"},
                "alvo": {"type": "number", "description": "Preço em reais que ela quer, se disse"},
            }, ["acao"]),
            executar=self._usar, risco=Risco.REVERSIVEL,
            descrever=lambda a: ("Vigiar preço", f"{a.get('acao')}: {visivel(str(a.get('produto') or ''))} "
                                                 f"{visivel(str(a.get('link') or ''))}"),
            grupo="internet", limite_s=60)]
