"""O único caminho até uma ferramenta: valida, decide se confirma, confirma, executa e corta.

A regra está em docs/06-root-e-seguranca.md e é aplicada aqui, em código. Nada do que o modelo
escreve muda o que este arquivo decide.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import re
import secrets
import time
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, PedidoConfirmacao, Resultado, Risco
from cerebro.nucleo.filtro import Chamada

log = logging.getLogger("sputnik.politica")

EXPIRA_MAXIMO = 60
FALHAS_IGUAIS = 3
MODOS_ROOT = ("senha", "clique", "livre")
# Servem para qualquer coisa: liberar uma delas seria liberar tudo. Confirmam sempre.
NUNCA_LIBERADAS = frozenset({"executar", "usar_acao"})
# O que uma ferramenta pode mandar direto ao card. Nada que se pareça com uma confirmação.
MOSTRAVEIS = frozenset({"volume"})


RECUSADO = Resultado("A pessoa não autorizou. Nada foi feito. Não tente de outro jeito: diga a ela que não foi feito.",
                     ok=False)


class Confirmacoes:
    """Uma confirmação por vez na tela. Só vale por clique ou tecla vindos do card, pelo id, uma vez."""

    def __init__(self, transmitir: Callable[[dict], None], ao_mudar: Callable[[bool], None]):
        self._transmitir = transmitir
        self._ao_mudar = ao_mudar
        self._vez = asyncio.Lock()
        self._id = ""
        self._resposta: asyncio.Future[bool] | None = None
        self._mensagem: dict | None = None
        self._recusa_geral = 0

    @property
    def pendente(self) -> dict | None:
        return self._mensagem

    async def pedir(self, p: PedidoConfirmacao) -> bool:
        rodada = self._recusa_geral
        async with self._vez:
            if rodada != self._recusa_geral:    # "parar tudo" enquanto esperava a vez
                return False
            self._id = "c" + secrets.token_hex(8)
            self._resposta = asyncio.get_running_loop().create_future()
            expira = max(1, min(p.expira_s, EXPIRA_MAXIMO))
            self._mensagem = {"t": "confirmar", "id": self._id, "risco": p.risco.value, "resumo": p.resumo,
                              "detalhe": p.detalhe, "expira_s": expira}
            self._transmitir(self._mensagem)
            self._ao_mudar(True)
            motivo = "cancelada"
            try:
                async with asyncio.timeout(expira):
                    ok = await self._resposta
                motivo = "confirmada" if ok else "recusada"
                return ok
            except TimeoutError:
                motivo = "expirou"
                return False
            finally:
                fim = {"t": "confirmar_fim", "id": self._id, "motivo": motivo}
                self._id, self._resposta, self._mensagem = "", None, None
                self._transmitir(fim)
                self._ao_mudar(False)

    def responder(self, id_: Any, ok: Any) -> bool:
        """Resposta do card. Id velho, repetido ou inventado não vale nada."""
        if not self._id or id_ != self._id or self._resposta is None or self._resposta.done():
            log.warning("resposta a uma confirmação que não existe mais: ignorada")
            return False
        self._resposta.set_result(ok is True)
        return True

    def recusar_todas(self) -> None:
        self._recusa_geral += 1
        if self._resposta and not self._resposta.done():
            self._resposta.set_result(False)


class Relogio:
    """Limite de tempo que não conta a espera por uma pessoa nem por ferramenta demorada."""

    def __init__(self, limite: float):
        self._limite = limite
        self._prazo: asyncio.Timeout | None = None
        self._resta = limite
        self._pausas = 0

    async def __aenter__(self) -> "Relogio":
        self._prazo = asyncio.timeout(self._limite)
        await self._prazo.__aenter__()
        return self

    async def __aexit__(self, *erro: Any) -> bool | None:
        assert self._prazo
        return await self._prazo.__aexit__(*erro)

    @asynccontextmanager
    async def pausado(self):
        assert self._prazo
        agora = asyncio.get_running_loop().time
        if self._pausas == 0:
            self._resta = max(0.0, (self._prazo.when() or agora()) - agora())
            self._prazo.reschedule(None)
        self._pausas += 1
        try:
            yield
        finally:
            self._pausas -= 1
            if self._pausas == 0 and not self._prazo.expired():
                self._prazo.reschedule(agora() + self._resta)


@dataclass
class Sessao:
    """Uma conversa em curso ou uma tarefa: o que a política precisa saber sobre ela."""

    externo: Callable[[], bool]                 # há conteúdo de fora no contexto agora?
    urls: frozenset[str] = frozenset()          # endereços que a própria pessoa escreveu
    informar: Callable[[str, float | None], None] = lambda passo, progresso: None
    relogio: Relogio | None = None
    ao_confirmar: Callable[[bool], None] = lambda esperando: None
    falhas: Counter = field(default_factory=Counter)
    recusados: set[str] = field(default_factory=set)
    # Depois de um "não", o modelo não pede outra autorização neste pedido: há os que tentam a mesma
    # coisa por outro caminho, até como root. O que ele já tinha pedido junto ainda é perguntado.
    barrada: bool = False


class DesistiuPorFalhas(Exception):
    """A mesma falha aconteceu vezes demais. A mensagem é o último erro."""


class Executor:
    def __init__(self, confirmacoes: Confirmacoes, *, modo_root: Callable[[], str] = lambda: "senha",
                 liberadas: Iterable[str] = (), corte: int = 6000,
                 mostrar: Callable[[dict[str, Any]], None] = lambda msg: None,
                 acompanhar: Callable[[str], None] = lambda linha: None):
        """`acompanhar` recebe uma linha por uso de ferramenta, para o modo debug. Não vai para o registro."""
        self._acompanhar = acompanhar
        self._confirmacoes = confirmacoes
        self._modo_root = modo_root
        self._liberadas = frozenset(liberadas) - NUNCA_LIBERADAS
        self._corte = corte
        self._transmitir = mostrar
        self._recursos: dict[str, asyncio.Lock] = {}

    @property
    def modo_root(self) -> str:
        """O modo em vigor, consultado a cada decisão. O que não der para entender vale como o mais seguro."""
        try:
            modo = self._modo_root()
        except Exception as e:
            log.error("não deu para ler o modo de root: %s", type(e).__name__)
            return "senha"
        return modo if modo in MODOS_ROOT else "senha"

    def precisa_confirmar(self, f: Ferramenta, args: dict[str, Any], risco: Risco, sessao: Sessao) -> bool:
        externo = sessao.externo()
        match risco:
            case Risco.LEITURA:
                return False
            case Risco.REVERSIVEL:
                return externo and any(_endereco(v) and _normal(v) not in {_normal(u) for u in sessao.urls}
                                       for v in _textos(args))
            case Risco.MUDA:
                return externo or f.nome not in self._liberadas
            case Risco.ROOT:
                return externo or self.modo_root != "livre"
        return True     # Risco.SEMPRE e qualquer valor inesperado

    async def executar(self, oferecidas: Sequence[Ferramenta], chamada: Chamada, sessao: Sessao) -> Resultado:
        """Roda uma chamada do modelo. Só levanta CancelledError ou DesistiuPorFalhas."""
        args = ", ".join(f"{k}: {v}" for k, v in chamada.argumentos.items() if k != "contar")
        self._acompanhar(f"usando {chamada.nome}" + (f" ({cortar(args, 160)})" if args else ""))
        inicio = time.monotonic()
        f = next((x for x in oferecidas if x.nome == chamada.nome), None)
        if f is None:
            nomes = ", ".join(x.nome for x in oferecidas)
            r = Resultado(f"A ferramenta {chamada.nome!r} não existe. As disponíveis são: {nomes}.", ok=False)
        elif erro := validar(chamada.argumentos, f.parametros):
            r = Resultado(f"Argumentos inválidos para {f.nome}: {erro}", ok=False)
        else:
            r = await self._autorizar_e_rodar(f, chamada.argumentos, sessao)
        r = replace(r, texto=cortar(r.texto, self._corte))
        self._acompanhar(f"{chamada.nome}: " + ((cortar(" ".join(r.texto.split()), 160) if chamada.nome == "investigar" else "pronto") if r.ok else f"não deu, {cortar(r.texto, 200)}")
                         + f" ({time.monotonic() - inicio:.1f} s)".replace(".", ","))
        if not r.ok:
            self._contar_falha(chamada, r.texto, sessao)
        return r

    def _contar_falha(self, chamada: Chamada, erro: str, sessao: Sessao) -> None:
        args = json.dumps(chamada.argumentos, sort_keys=True, ensure_ascii=False, default=str)
        for chave in ((chamada.nome, "args", args), (chamada.nome, "erro", erro)):
            sessao.falhas[chave] += 1
            if sessao.falhas[chave] >= FALHAS_IGUAIS:
                raise DesistiuPorFalhas(erro)

    async def _autorizar_e_rodar(self, f: Ferramenta, argumentos: dict[str, Any], sessao: Sessao) -> Resultado:
        # Cópia própria: nada altera os argumentos entre a confirmação e a execução.
        args = copy.deepcopy(argumentos)
        try:
            risco = _risco(f, args)
            confirmado = None
            if self.precisa_confirmar(f, args, risco, sessao):
                if sessao.barrada:
                    return RECUSADO
                resumo, detalhe = _descrever(f, args)
                if not await self._confirmar(PedidoConfirmacao(risco, resumo, detalhe, EXPIRA_MAXIMO), sessao):
                    return RECUSADO
                confirmado = detalhe
            async with self._em_fila(f.recurso(copy.deepcopy(args)) if f.recurso else None):
                # A espera pode ter mudado o risco, o que há no contexto ou a própria ação.
                risco_agora = _risco(f, args)
                if confirmado is None:
                    if self.precisa_confirmar(f, args, risco_agora, sessao):
                        return Resultado("A situação mudou antes de executar. Nada foi feito.", ok=False)
                elif risco_agora is not risco or _descrever(f, args)[1] != confirmado:
                    return Resultado("A ação mudou depois da confirmação. Nada foi feito.", ok=False)
                return await self._rodar(f, args, sessao, confirmado)
        except ErroDeFerramenta as e:
            return Resultado(str(e) or "A ferramenta falhou.", ok=False, externo=e.externo)
        except Exception as e:
            # Só o tipo: a mensagem do erro pode conter o que a pessoa disse ou leu.
            log.error("falha interna na ferramenta %s: %s", f.nome, type(e).__name__)
            return Resultado(f"A ferramenta {f.nome} falhou por um erro interno. Nada garante que tenha funcionado.",
                             ok=False)

    async def _rodar(self, f: Ferramenta, args: dict, sessao: Sessao, confirmado: str | None) -> Resultado:
        relogio = Relogio(f.limite_s)
        ja_usado = confirmado is None

        async def confirmar(p: PedidoConfirmacao) -> bool:
            # A ferramenta pode pedir a mesma confirmação que acabou de ser dada: vale uma vez.
            nonlocal ja_usado
            if not ja_usado and p.detalhe == confirmado:
                ja_usado = True
                return True
            async with relogio.pausado():
                return await self._confirmar(p, sessao)

        # Endereço que a pessoa acabou de autorizar vale como dito por ela, só nesta execução.
        urls = sessao.urls
        if confirmado is not None:
            urls |= {u for v in _textos(args) if _endereco(v) for u in (v.strip(), "https://" + _normal(v))}
        contexto = Contexto(externo=sessao.externo(), confirmar=confirmar, informar=sessao.informar,
                            urls_do_usuario=urls, mostrar=self._mostrar)
        try:
            async with relogio:
                if f.demorada and sessao.relogio:
                    async with sessao.relogio.pausado():
                        r = await f.executar(args, contexto)
                else:
                    r = await f.executar(args, contexto)
        except TimeoutError:
            return Resultado(f"{f.nome} passou do limite de {f.limite_s:g} segundos e foi interrompida.", ok=False)
        if not isinstance(r, Resultado):
            raise TypeError("a ferramenta não devolveu Resultado")
        return r

    def _mostrar(self, msg: dict[str, Any]) -> None:
        if msg.get("t") in MOSTRAVEIS:
            self._transmitir(msg)
        else:
            log.error("mensagem de ferramenta ao card recusada: %.30r", msg.get("t"))

    async def _confirmar(self, p: PedidoConfirmacao, sessao: Sessao) -> bool:
        if p.detalhe in sessao.recusados:       # não insiste no que já foi recusado
            return False
        sessao.ao_confirmar(True)
        try:
            if sessao.relogio:
                async with sessao.relogio.pausado():
                    ok = await self._confirmacoes.pedir(p)
            else:
                ok = await self._confirmacoes.pedir(p)
        finally:
            sessao.ao_confirmar(False)
        if not ok:
            sessao.recusados.add(p.detalhe)
        return ok

    @asynccontextmanager
    async def _em_fila(self, recurso: str | None):
        if recurso is None:
            yield
            return
        trava = self._recursos.setdefault(recurso, asyncio.Lock())
        try:
            async with trava:
                yield
        finally:
            if not trava.locked() and not trava._waiters:   # type: ignore[attr-defined]
                self._recursos.pop(recurso, None)

    async def executar_varias(self, oferecidas: Sequence[Ferramenta], chamadas: Sequence[Chamada],
                              sessao: Sessao, ao_terminar: Callable[[Chamada, Resultado], None]) -> None:
        """Leituras vizinhas rodam juntas; o que muda algo roda em ordem, depois das anteriores."""
        i = 0
        while i < len(chamadas):
            grupo = [chamadas[i]]
            while self._leitura(oferecidas, grupo[-1]) and i + len(grupo) < len(chamadas) \
                    and self._leitura(oferecidas, chamadas[i + len(grupo)]):
                grupo.append(chamadas[i + len(grupo)])
            async with asyncio.TaskGroup() as tg:
                feitas = [tg.create_task(self._sem_levantar(oferecidas, c, sessao)) for c in grupo]
            desistiu = None
            for c, feita in zip(grupo, feitas):
                r = feita.result()
                if isinstance(r, DesistiuPorFalhas):
                    desistiu = r
                    r = Resultado(str(r), ok=False)
                # Aqui a marca de conteúdo externo entra no contexto, antes da próxima chamada.
                ao_terminar(c, r)
            if desistiu:
                raise desistiu
            i += len(grupo)
        sessao.barrada = bool(sessao.recusados)

    async def _sem_levantar(self, oferecidas, chamada, sessao) -> Resultado | DesistiuPorFalhas:
        try:
            return await self.executar(oferecidas, chamada, sessao)
        except DesistiuPorFalhas as e:
            return e

    @staticmethod
    def _leitura(oferecidas: Sequence[Ferramenta], c: Chamada) -> bool:
        f = next((x for x in oferecidas if x.nome == c.nome), None)
        try:
            return f is not None and _risco(f, copy.deepcopy(c.argumentos)) is Risco.LEITURA
        except Exception:
            return False


def _risco(f: Ferramenta, args: dict[str, Any]) -> Risco:
    try:
        risco = f.risco(copy.deepcopy(args)) if callable(f.risco) else f.risco
        return Risco(risco)
    except ErroDeFerramenta:
        raise
    except Exception as e:
        log.error("risco de %s não calculado: %s", f.nome, type(e).__name__)
        return Risco.SEMPRE


def _descrever(f: Ferramenta, args: dict[str, Any]) -> tuple[str, str]:
    if f.descrever:
        resumo, detalhe = f.descrever(copy.deepcopy(args))
        return str(resumo), str(detalhe)
    return f"Usar a ferramenta {f.nome}", f"{f.nome} {json.dumps(args, ensure_ascii=False, indent=1)}"


def cortar(texto: str, limite: int) -> str:
    if len(texto) <= limite:
        return texto
    return texto[:limite] + f"\n[Resultado cortado: {limite} de {len(texto)} caracteres.]"


_TIPOS = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}


def validar(valor: Any, esquema: dict[str, Any], onde: str = "") -> str | None:
    """Confere o essencial do JSON Schema e devolve o erro em português, para o modelo corrigir."""
    nome = onde or "argumentos"
    tipo = esquema.get("type")
    if isinstance(tipo, str) and tipo in _TIPOS:
        if not isinstance(valor, _TIPOS[tipo]) or (isinstance(valor, bool) and tipo != "boolean"):
            return f"{nome} deveria ser do tipo {tipo}"
    if "enum" in esquema and valor not in esquema["enum"]:
        return f"{nome} deveria ser um destes: {', '.join(map(str, esquema['enum']))}"
    if isinstance(valor, dict):
        campos = esquema.get("properties") or {}
        for falta in esquema.get("required") or ():
            if falta not in valor:
                return f"falta o argumento {falta!r}"
        for chave, v in valor.items():
            if chave in campos:
                if erro := validar(v, campos[chave], f"{onde}.{chave}" if onde else chave):
                    return erro
            elif campos and esquema.get("additionalProperties") is not True:
                return f"o argumento {chave!r} não existe. Use: {', '.join(campos)}"
    if isinstance(valor, list) and isinstance(esquema.get("items"), dict):
        for i, v in enumerate(valor):
            if erro := validar(v, esquema["items"], f"{nome}[{i}]"):
                return erro
    return None


def _textos(valor: Any) -> list[str]:
    if isinstance(valor, str):
        return [valor]
    if isinstance(valor, dict):
        valor = list(valor.values())
    return [t for v in valor for t in _textos(v)] if isinstance(valor, list) else []


_ENDERECO = re.compile(r"\s*(?:[a-z][a-z0-9+.-]*:\S|www\.|[\w-]+(?:\.[\w-]+)+(?:[/:?#]|\s*$))", re.I)
_URL_DITA = re.compile(r"(?:https?://|www\.)[^\s<>\"']+|\b[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?:/[^\s<>\"']*)?", re.I)


def _endereco(texto: str) -> bool:
    """Parece endereço de internet ou de aplicativo. Na dúvida, sim: o custo é só confirmar."""
    return bool(_ENDERECO.match(texto)) and not texto.lstrip().startswith(("/", "~", "./"))


def _normal(url: str) -> str:
    return re.sub(r"^(?:https?://)?(?:www\.)?", "", url.strip(), flags=re.I).rstrip("/")


def urls_ditas(texto: str) -> frozenset[str]:
    """Endereços escritos pela pessoa, como ela escreveu e na forma completa."""
    achadas = {u.rstrip(".,;:!?)") for u in _URL_DITA.findall(texto)}
    return frozenset(achadas | {"https://" + u for u in achadas if "://" not in u})
