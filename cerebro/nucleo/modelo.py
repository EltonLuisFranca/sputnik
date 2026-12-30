"""Conversa com o modelo de linguagem. O resto do cérebro só conhece `Modelo.gerar`."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
from collections.abc import Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from cerebro.contratos import Ferramenta
from cerebro.nucleo.filtro import Chamada, Separador
from cerebro.nucleo.placa import MB, Placa

log = logging.getLogger("sputnik.modelo")

AO_VIVO, FUNDO = 0, 1       # prioridades: a conversa passa na frente das tarefas


class ErroDoModelo(Exception):
    """O servidor respondeu, mas não vai dar certo tentando de novo. Mensagem para a pessoa."""


class ServidorForaDoAr(Exception):
    pass


@dataclass
class Geracao:
    texto: str = ""
    chamadas: list[Chamada] = field(default_factory=list)
    malformada: bool = False    # tentou chamar uma ferramenta e escreveu errado


class Modelo(Protocol):
    async def gerar(self, mensagens: list[dict[str, Any]], ferramentas: Sequence[Ferramenta] = (), *,
                    prioridade: int = AO_VIVO, ao_texto: Callable[[str], None] | None = None) -> Geracao: ...


class Fila:
    """Vagas no servidor de modelos. Quem conversa ao vivo toma a vaga de uma tarefa de fundo, que
    recomeça a geração depois."""

    def __init__(self, vagas: int = 1):
        self._livres = max(1, vagas)
        self._espera: list[tuple[int, int, asyncio.Future]] = []
        self._ordem = 0
        self._cedem: list[Callable[[], None]] = []

    @asynccontextmanager
    async def vaga(self, prioridade: int, ceder: Callable[[], None] | None = None):
        await self._entrar(prioridade)
        if ceder:
            self._cedem.append(ceder)
        try:
            yield
        finally:
            if ceder and ceder in self._cedem:
                self._cedem.remove(ceder)
            self._sair()

    async def _entrar(self, prioridade: int) -> None:
        if self._livres > 0 and not self._espera:
            self._livres -= 1
            return
        self._ordem += 1
        futuro = asyncio.get_running_loop().create_future()
        item = (prioridade, self._ordem, futuro)
        self._espera.append(item)
        if prioridade == AO_VIVO and self._cedem:
            self._cedem.pop()()
        try:
            await futuro
        except asyncio.CancelledError:
            if item in self._espera:
                self._espera.remove(item)
            else:
                self._sair()        # a vaga já era nossa
            raise

    def _sair(self) -> None:
        self._espera = [e for e in self._espera if not e[2].done()]
        if self._espera:
            proximo = min(self._espera, key=lambda e: e[:2])
            self._espera.remove(proximo)
            proximo[2].set_result(None)
        else:
            self._livres += 1


def descrever_ferramenta(f: Ferramenta) -> dict[str, Any]:
    return {"type": "function",
            "function": {"name": f.nome, "description": f.descricao, "parameters": f.parametros}}


CHAMADAS_DEMAIS = 8
# O modelo errou a escrita da chamada, e o Ollama devolve isso como falha dele (500). Não é: basta refazer.
_MAL_ESCRITA = re.compile(r"looks like (?:object|array)|can't find closing|tool call|unexpected end of JSON|invalid character", re.I)
PENSAR_ATE = 300     # tokens de raciocínio para julgar o resultado de um comando: uns 6 segundos


class Ollama:
    def __init__(self, config: dict[str, Any], transporte: httpx.AsyncBaseTransport | None = None,
                 placa: Placa | None = None):
        self._c = config
        self._placa = placa
        self._camadas = self._precisa_mb = 0
        # Fechada enquanto o modelo carrega: medir a placa nessa hora veria o próprio modelo ocupando-a, e
        # o pedido mandaria recarregar tudo em versão reduzida.
        self._carga = asyncio.Lock()
        self.ao_carregar: Callable[[], None] = lambda: None
        self.nome = config["nome"]
        self._http = httpx.AsyncClient(
            base_url=config["servidor"], transport=transporte, trust_env=False,
            timeout=httpx.Timeout(config["limite_s"], connect=3))
        self._fila = Fila(int(config["simultaneos"]))
        self._capacidades: frozenset[str] | None = None

    async def encerrar(self) -> None:
        await self._http.aclose()

    async def verificar(self) -> frozenset[str]:
        """Confere se o servidor responde e o que o modelo sabe fazer, sem confiar no nome dele."""
        try:
            r = await self._http.post("/api/show", json={"model": self.nome}, timeout=10)
        except httpx.HTTPError as e:
            self._capacidades = None
            raise ServidorForaDoAr from e
        if r.status_code == 404:
            raise ErroDoModelo(f"O modelo {self.nome} não está instalado no Ollama")
        if r.status_code != 200:
            raise ServidorForaDoAr
        capacidades = frozenset(r.json().get("capabilities") or ())
        if "tools" not in capacidades:
            raise ErroDoModelo(f"O modelo {self.nome} não sabe usar ferramentas")
        self._capacidades = capacidades
        if self._placa and not self._precisa_mb:
            await self._medir(r.json().get("model_info") or {})
        return capacidades

    async def _medir(self, info: dict[str, Any]) -> None:
        """Quanto o modelo ocupa na placa: o arquivo mais a memória da conversa."""
        def n(fim: str) -> int:
            return next((v for k, v in info.items() if k.endswith(fim) and ".vision." not in k and isinstance(v, int)), 0)
        cabecas, blocos = n(".attention.head_count"), n(".block_count")
        try:
            r = await self._http.get("/api/tags", timeout=10)
            arquivo = next((m["size"] for m in r.json()["models"] if m["name"] == self.nome), 0)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return
        if arquivo and cabecas and blocos:
            conversa = 4 * blocos * n(".attention.head_count_kv") * n(".embedding_length") // cabecas * self._c["contexto"]
            self._camadas, self._precisa_mb = blocos + 1, (arquivo + conversa) // MB

    async def _carregado(self) -> dict[str, Any] | None:
        """O modelo como está agora no servidor; vazio se não está. None: o servidor não disse."""
        try:
            r = await self._http.get("/api/ps", timeout=5)
            return next((m for m in r.json()["models"] if m.get("name") == self.nome), {})
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return None

    async def _opcoes(self) -> dict[str, Any]:
        """Na hora de carregar com pouca memória de vídeo, parte do modelo fica no processador: mais
        lento, mas a tela não cai. Já carregado, nada muda: outro valor faria o servidor recarregar."""
        opcoes = {"num_ctx": self._c["contexto"]}
        if self._placa and self._precisa_mb and await self._carregado() == {}:
            self.ao_carregar()
            camadas = self._placa.camadas(self._precisa_mb, self._camadas)
            if camadas is not None:
                log.warning("pouca memória de vídeo: %d de %d camadas na placa", camadas, self._camadas)
                opcoes["num_gpu"] = camadas
        return opcoes

    async def vigiar_placa(self, intervalo: float = 2) -> None:
        """Outro programa precisou da memória: solta o modelo. O próximo pedido carrega o que couber."""
        while self._placa:
            await asyncio.sleep(intervalo)
            if self._placa.apertada() and (await self._carregado() or {}).get("size_vram"):
                log.warning("memória de vídeo no fim: soltando o modelo")
                try:
                    await self._http.post("/api/generate", json={"model": self.nome, "keep_alive": 0})
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(10)     # dá tempo de a placa devolver

    async def aquecer(self) -> None:
        """Carrega o modelo antes do primeiro pedido, com o mesmo contexto que será usado."""
        try:
            async with self._carga:
                atual = await self._carregado() or {}
                na_placa = atual.get("size_vram", 0)
                if self._placa and na_placa < atual.get("size", 0) \
                        and self._placa.camadas(self._precisa_mb, self._camadas, na_placa // MB) is None:
                    # Ficou em parte no processador de quando faltou memória, e agora cabe inteiro.
                    await self._http.post("/api/generate", json={"model": self.nome, "keep_alive": 0})
                    await asyncio.sleep(3)
                await self._http.post("/api/generate", json={
                    "model": self.nome, "keep_alive": self._c["manter_carregado"],
                    "options": await self._opcoes()})
        except httpx.HTTPError:
            pass        # quem percebe a queda é o próximo pedido ou a vigia

    async def adiantar(self) -> None:
        """Ouviu o nome: se o modelo saiu da placa, ele já vai voltando enquanto a pessoa fala."""
        if self._capacidades is not None and not self._carga.locked() and await self._carregado() == {}:
            await self.aquecer()

    async def gerar(self, mensagens: list[dict[str, Any]], ferramentas: Sequence[Ferramenta] = (), *,
                    prioridade: int = AO_VIVO, ao_texto: Callable[[str], None] | None = None,
                    pensar: bool = False) -> Geracao:
        """`pensar` liga o raciocínio só neste pedido, para julgar o resultado de uma investigação."""
        if self._capacidades is None:
            await self.verificar()
        corpo = self._corpo(mensagens, ferramentas, prioridade, pensar)
        nomes = [f.nome for f in ferramentas]
        if prioridade == AO_VIVO:
            async with self._fila.vaga(prioridade):
                return await self._pedir(corpo, nomes, ao_texto)
        while True:     # uma tarefa pode perder a vaga para a conversa e recomeçar
            pedido: asyncio.Task[Geracao] | None = None
            cedeu = False

            def ceder() -> None:
                nonlocal cedeu
                cedeu = True
                if pedido:
                    pedido.cancel()

            async with self._fila.vaga(prioridade, ceder):
                pedido = asyncio.create_task(self._pedir(corpo, nomes, ao_texto))
                try:
                    return await pedido
                except asyncio.CancelledError:
                    if not cedeu or not pedido.cancelled() or _me_cancelaram():
                        pedido.cancel()
                        raise

    async def olhar(self, imagem: bytes, pergunta: str) -> str:
        """O que há numa imagem. Fora da conversa: a imagem ocuparia a memória dela em todos os pedidos seguintes."""
        if "vision" not in (self._capacidades or await self.verificar()):
            raise ErroDoModelo("O modelo configurado não enxerga imagens")
        mensagem = {"role": "user", "content": pergunta, "images": [base64.b64encode(imagem).decode()]}
        corpo = self._corpo([mensagem], (), AO_VIVO)
        corpo["options"] |= {"temperature": 0, "num_predict": 700}
        async with self._fila.vaga(AO_VIVO):
            return (await self._pedir(corpo, [], None)).texto or "Não consegui entender a imagem."

    def _corpo(self, mensagens: list[dict], ferramentas: Sequence[Ferramenta], prioridade: int,
               pensar: bool = False) -> dict:
        corpo: dict[str, Any] = {
            "model": self.nome, "messages": mensagens, "stream": True,
            "keep_alive": self._c["manter_carregado"],
            "options": {"temperature": self._c["temperatura"],
                        "num_predict": self._c["maximo_conversa" if prioridade == AO_VIVO and not pensar else "maximo_tarefas"]},
        }
        if ferramentas:
            corpo["tools"] = [descrever_ferramenta(f) for f in ferramentas]
        if "thinking" in (self._capacidades or ()):
            modo = self._c["raciocinio_conversa" if prioridade == AO_VIVO else "raciocinio_tarefas"]
            if pensar:
                modo = "ligado"
                corpo["pensar_ate"] = PENSAR_ATE
            corpo["think"] = modo == "ligado"
            if modo == "suprimido":
                corpo["messages"] = [*mensagens, {"role": "assistant", "content": "<think>\n\n</think>\n\n"}]
        return corpo

    async def _pedir(self, corpo: dict, nomes: list[str], ao_texto: Callable[[str], None] | None) -> Geracao:
        """Com `pensar`, o raciocínio tem um limite: passou dele, o modelo segue de onde parou, já decidindo.
        Solto, ele chegou a pensar quase dois minutos antes de um único comando."""
        limite = corpo.pop("pensar_ate", 0)
        pensado: list[str] = []
        g = await self._uma_vez(corpo, nomes, ao_texto, pensado, limite)
        if g is None:
            ideia = "".join(pensado).strip()
            corpo["think"] = False
            corpo["messages"] = [*corpo["messages"], {"role": "assistant", "content": f"<think>\n{ideia}\n\nChega de pensar: ou "
                                 "rodo o próximo comando, ou respondo com o que vi.\n</think>\n\n"}]
            g = await self._uma_vez(corpo, nomes, ao_texto, [], 0)
        assert g is not None
        return g

    async def _uma_vez(self, corpo: dict, nomes: list[str], ao_texto: Callable[[str], None] | None,
                       pensado: list[str], limite: int) -> Geracao | None:
        """Nada quando o raciocínio passou do limite, em pedaços (cerca de um token cada)."""
        if self._carga.locked():
            self.ao_carregar()
        async with self._carga:
            corpo["options"].pop("num_gpu", None)
            corpo["options"].update(await self._opcoes())
        separador = Separador(nomes)
        g = Geracao()

        def mostrar(texto: str) -> None:
            if texto:
                g.texto += texto
                if ao_texto:
                    ao_texto(texto)

        try:
            async with self._http.stream("POST", "/api/chat", json=corpo) as r:
                if r.status_code != 200:
                    motivo = (await r.aread())[:2000].decode("utf-8", "replace")
                    if r.status_code == 500 and _MAL_ESCRITA.search(motivo):
                        g.malformada = True
                        return g
                    raise _erro(r.status_code, motivo)
                async for linha in r.aiter_lines():
                    if not linha:
                        continue
                    dado = json.loads(linha)
                    if dado.get("error") and _MAL_ESCRITA.search(str(dado["error"])):
                        g.malformada = not g.chamadas
                        return g
                    if dado.get("error"):
                        raise _erro(500, str(dado["error"]))
                    msg = dado.get("message") or {}
                    # msg["thinking"] é o raciocínio: nunca sai daqui.
                    if limite and msg.get("thinking"):
                        pensado.append(msg["thinking"])
                        if len(pensado) >= limite:
                            return None
                    mostrar(separador.alimentar(msg.get("content") or ""))
                    for c in msg.get("tool_calls") or ():
                        f = c.get("function") or {}
                        argumentos = f.get("arguments")
                        g.chamadas.append(Chamada(str(f.get("name")),
                                                  argumentos if isinstance(argumentos, dict) else {}))
                    if len(g.chamadas) >= CHAMADAS_DEMAIS:
                        break       # entrou em laço, repetindo a mesma chamada sem fim
        except (httpx.HTTPError, httpx.StreamError, json.JSONDecodeError) as e:
            raise ServidorForaDoAr from e
        mostrar(separador.terminar())
        g.chamadas += separador.chamadas
        g.malformada = separador.malformada and not g.chamadas
        g.texto = g.texto.strip()
        return g


def _me_cancelaram() -> bool:
    eu = asyncio.current_task()
    return bool(eu and eu.cancelling())


def _erro(status: int, texto: str) -> Exception:
    baixo = texto.lower()
    if "memory" in baixo or "vram" in baixo:
        return ErroDoModelo("Falta memória na placa de vídeo para este modelo. Escolha um menor")
    if status == 404:
        return ErroDoModelo("O modelo configurado não está instalado no Ollama")
    if status in (502, 503, 504):
        return ServidorForaDoAr()
    log.error("o servidor de modelos respondeu %s", status)
    return ErroDoModelo("O servidor de modelos não conseguiu responder")
