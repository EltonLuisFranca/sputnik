"""Cronômetros e contagens regressivas. Quem conta na tela é o card; aqui fica a hora de início,
gravada em disco para sobreviver a um reinício."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco

log = logging.getLogger("sputnik.relogio")
MAXIMO = 5
ACOES = ("iniciar", "pausar", "continuar", "parar", "situacao")


def por_extenso(segundos: float) -> str:
    s = max(0, round(segundos))
    partes = [(s // 3600, "hora"), (s % 3600 // 60, "minuto"), (s % 60, "segundo")]
    ditas = [f"{n} {nome}{'s' if n > 1 else ''}" for n, nome in partes if n] or ["0 segundos"]
    return ditas[0] if len(ditas) == 1 else f"{', '.join(ditas[:-1])} e {ditas[-1]}"


class Relogios:
    """`transmitir` manda uma mensagem ao card. `acabou` recebe a frase do fim da contagem."""

    def __init__(self, arquivo: Path, transmitir: Callable[[dict[str, Any]], None],
                 acabou: Callable[[str], None], agora: Callable[[], float] = time.time) -> None:
        self._arquivo, self._transmitir, self._acabou, self._agora = arquivo, transmitir, acabou, agora
        self._itens: dict[str, dict[str, Any]] = {}
        self._alarmes: dict[str, asyncio.TimerHandle] = {}

    async def iniciar(self) -> None:
        try:
            salvos = json.loads(self._arquivo.read_text())
            self._itens = {r["id"]: r for r in salvos
                           if isinstance(r["inicio"], int | float) and r["situacao"] in ("rodando", "pausado")}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError):
            log.warning("arquivo de cronômetros ilegível: começando do zero")
        for r in list(self._itens.values()):
            self._armar(r)

    async def encerrar(self) -> None:
        for alarme in self._alarmes.values():
            alarme.cancel()
        self._alarmes.clear()

    def mensagens(self) -> list[dict[str, Any]]:
        """Para o `sincronizar` do card."""
        return [self._mensagem(r) for r in self._itens.values()]

    def mandar(self, id_: Any, acao: Any) -> None:
        """Botões do card. Pedido que não faz mais sentido é ignorado."""
        if id_ in self._itens and acao in ("pausar", "continuar", "parar"):
            self._mudar(self._itens[id_], acao)

    def ferramentas(self) -> list[Ferramenta]:
        return [Ferramenta(
            nome="cronometro",
            descricao="Cronometra uma atividade ou faz contagem regressiva (timer), visível na tela. Use quando "
                      "pedirem para cronometrar, marcar o tempo ou avisar daqui a alguns minutos. Sem minutos "
                      "nem segundos, conta para cima.",
            parametros={
                "type": "object",
                "properties": {
                    "acao": {"type": "string", "enum": list(ACOES)},
                    "nome": {"type": "string", "description": "Nome curto da atividade, se a pessoa disser"},
                    "minutos": {"type": "number", "description": "Só para contagem regressiva"},
                    "segundos": {"type": "number", "description": "Só para contagem regressiva"},
                },
                "required": ["acao"],
                "additionalProperties": False,
            },
            executar=self._executar, risco=Risco.REVERSIVEL, grupo="sistema", limite_s=5,
        )]

    # ── por dentro ──

    async def _executar(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        acao, nome = args.get("acao"), str(args.get("nome") or "").strip()[:40]
        if acao not in ACOES:
            raise ErroDeFerramenta(f"'acao' precisa ser um destes: {', '.join(ACOES)}.")
        if acao == "iniciar":
            return Resultado(self._criar(nome, self._duracao(args)))
        if acao == "situacao":
            return Resultado(" ".join(self._frase(r) for r in self._itens.values()) or "Nada sendo cronometrado.")
        r = self._achar(nome, acao)
        return Resultado(self._mudar(r, acao))

    @staticmethod
    def _duracao(args: dict[str, Any]) -> float | None:
        total = 0.0
        for chave, fator in (("minutos", 60), ("segundos", 1)):
            valor = args.get(chave)
            if valor is None:
                continue
            if isinstance(valor, bool) or not isinstance(valor, int | float) or not 0 <= valor <= 100_000:
                raise ErroDeFerramenta(f"'{chave}' precisa ser um número positivo.")
            total += valor * fator
        if total > 24 * 3600:
            raise ErroDeFerramenta("O máximo é 24 horas.")
        return total or None

    def _criar(self, nome: str, duracao: float | None) -> str:
        if len(self._itens) >= MAXIMO:
            raise ErroDeFerramenta(f"Já há {MAXIMO} contagens. Pare uma antes.")
        numero = 1 + max((int(i[1:]) for i in self._itens), default=0)
        r = {"id": f"k{numero}", "nome": nome or ("Timer" if duracao else "Cronômetro"),
             "modo": "temporizador" if duracao else "cronometro", "situacao": "rodando",
             "inicio": self._agora(), "duracao": duracao, "decorrido": 0.0}
        self._itens[r["id"]] = r
        self._armar(r)
        self._publicar(r)
        return f"{r['nome']}: contagem de {por_extenso(duracao)} iniciada." if duracao else f"{r['nome']} iniciado."

    def _achar(self, nome: str, acao: str) -> dict[str, Any]:
        if not self._itens:
            raise ErroDeFerramenta("Nada está sendo cronometrado.")
        iguais = [r for r in self._itens.values() if nome and nome.casefold() in r["nome"].casefold()]
        servem = iguais or list(self._itens.values())
        if len(servem) > 1 and acao != "parar":
            quer = "rodando" if acao == "pausar" else "pausado"
            servem = [r for r in servem if r["situacao"] == quer] or servem
        if len(servem) > 1:
            raise ErroDeFerramenta(f"Há mais de um: {', '.join(r['nome'] for r in servem)}. Diga o nome.")
        return servem[0]

    def _mudar(self, r: dict[str, Any], acao: str) -> str:
        if acao == "parar":
            frase = f"{r['nome']} parado em {por_extenso(self._decorrido(r))}."
            self._remover(r, "removido")
            return frase
        if acao == "pausar" and r["situacao"] == "rodando":
            r["decorrido"], r["situacao"] = self._decorrido(r), "pausado"
        elif acao == "continuar" and r["situacao"] == "pausado":
            r["inicio"], r["situacao"] = self._agora() - r["decorrido"], "rodando"
        self._armar(r)
        self._publicar(r)
        return self._frase(r)

    def _decorrido(self, r: dict[str, Any]) -> float:
        return r["decorrido"] if r["situacao"] == "pausado" else max(0.0, self._agora() - r["inicio"])

    def _frase(self, r: dict[str, Any]) -> str:
        pausado = ", pausado" if r["situacao"] == "pausado" else ""
        if r["duracao"]:
            return f"{r['nome']}: faltam {por_extenso(r['duracao'] - self._decorrido(r))}{pausado}."
        return f"{r['nome']}: {por_extenso(self._decorrido(r))}{pausado}."

    def _armar(self, r: dict[str, Any]) -> None:
        if alarme := self._alarmes.pop(r["id"], None):
            alarme.cancel()
        if r["duracao"] and r["situacao"] == "rodando":
            falta = max(0.0, r["duracao"] - self._decorrido(r))
            # o relógio do laço para durante a suspensão: confere de novo a cada minuto
            self._alarmes[r["id"]] = asyncio.get_running_loop().call_later(min(falta, 60), self._conferir, r)

    def _conferir(self, r: dict[str, Any]) -> None:
        self._alarmes.pop(r["id"], None)
        if self._itens.get(r["id"]) is not r or r["situacao"] != "rodando":
            return
        if self._decorrido(r) < r["duracao"] - 0.05:
            self._armar(r)
            return
        self._remover(r, "fim")
        self._acabou(f"Acabou o tempo: {r['nome']}." if r["nome"] != "Timer" else "Acabou o tempo.")

    def _remover(self, r: dict[str, Any], situacao: str) -> None:
        if alarme := self._alarmes.pop(r["id"], None):
            alarme.cancel()
        r["decorrido"] = self._decorrido(r)
        self._itens.pop(r["id"], None)
        r["situacao"] = situacao
        self._publicar(r)

    def _mensagem(self, r: dict[str, Any]) -> dict[str, Any]:
        return {"t": "relogio", **r}

    def _publicar(self, r: dict[str, Any]) -> None:
        self._transmitir(self._mensagem(r))
        try:
            self._arquivo.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            novo = self._arquivo.with_suffix(".novo")
            novo.write_text(json.dumps(list(self._itens.values()), ensure_ascii=False))
            novo.replace(self._arquivo)
        except OSError as erro:
            log.warning("não deu para gravar os cronômetros: %s", erro.strerror)
