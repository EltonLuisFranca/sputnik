"""Bom dia e "posso comprar isso?". As contas são feitas aqui: um modelo pequeno erra soma e data.

    [rotina]
    cidade = "São Paulo"

    [financas]                 # um servidor MCP com estas quatro consultas
    servidor = "exemplo"
    contas = "list-accounts"
    previsao = "get-cashflow-forecast"
    mes = "get-month-summary"
    tarefas = "list-tasks"
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from typing import Any

import httpx

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco
from cerebro.ferramentas.comum import inteiro, objeto, texto, visivel
from cerebro.ferramentas.programas import simples
from cerebro.precos import numero, reais

log = logging.getLogger("sputnik.rotina")
OLHAR_DIAS = 45
_GASTAR = {"checking", "wallet"}
_CEU = {0: "céu limpo", 1: "quase sem nuvens", 2: "parcialmente nublado", 3: "nublado", 45: "neblina", 48: "neblina",
        51: "garoa", 53: "garoa", 55: "garoa forte", 61: "chuva fraca", 63: "chuva", 65: "chuva forte",
        80: "pancadas de chuva", 81: "pancadas de chuva", 82: "temporal", 95: "trovoadas", 96: "trovoadas com granizo",
        99: "trovoadas com granizo"}


def _dinheiro(v: Any) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _dia(d: date) -> str:
    return d.strftime("%d/%m")


def somar_previsao(livre: dict[int, float], previsao: dict[str, Any], hoje: date) -> list[tuple[date, float]]:
    """Saldo livre de todas as contas juntas, a cada dia em que algo muda."""
    agora = dict(livre)
    mudancas: dict[date, dict[int, float]] = {}
    for conta in previsao.get("accounts", []):
        if conta["id"] in livre:
            for d in conta.get("days", []):
                mudancas.setdefault(date.fromisoformat(d["date"]), {})[conta["id"]] = _dinheiro(
                    d.get("free_balance", d.get("balance")))
    serie = [(hoje, sum(agora.values()))]
    for quando in sorted(mudancas):
        agora |= mudancas[quando]
        serie.append((quando, sum(agora.values())))
    return serie


def avaliar(valor: float, parcelas: int, serie: list[tuple[date, float]]) -> tuple[str, float, date]:
    """Conclusão, menor saldo livre depois da compra e o dia dele."""
    hoje, parcela = serie[0][0], valor / parcelas

    def pago(quando: date) -> float:
        meses = (quando.year - hoje.year) * 12 + quando.month - hoje.month
        return parcela * min(parcelas, meses + 1)
    pior, quando = min((saldo - pago(d), d) for d, saldo in serie)
    if serie[0][1] < parcela:
        return "Não dá: não há saldo livre para isso hoje.", pior, quando
    if pior < 0:
        return f"Melhor não: daria para pagar hoje, mas em {_dia(quando)} faltariam {reais(-pior)} para as contas.", pior, quando
    return f"Pode: no dia mais apertado, {_dia(quando)}, ainda sobrariam {reais(pior)}.", pior, quando


class Rotina:
    """`ler(servidor, acao, argumentos)` consulta o MCP. `novidades` traz avisos que ficaram guardados."""

    def __init__(self, config: dict[str, Any], ler: Callable[[str, str, dict[str, Any]], Awaitable[Any]],
                 novidades: Callable[[], list[str]] = list, hoje: Callable[[], date] = date.today) -> None:
        self._cidade = str((config.get("rotina") or {}).get("cidade") or "")
        self._financas = config.get("financas") or {}
        self._ler, self._novidades, self._hoje = ler, novidades, hoje

    async def _consultar(self, qual: str, **argumentos: Any) -> Any:
        if not self._financas.get("servidor") or not self._financas.get(qual):
            raise ErroDeFerramenta("As finanças não estão ligadas na configuração.")
        return await self._ler(self._financas["servidor"], self._financas[qual], argumentos)

    async def _tempo(self) -> str:
        if not self._cidade:
            return "Tempo: a cidade não está na configuração."
        async with httpx.AsyncClient(timeout=8, trust_env=False) as c:
            lugar = (await c.get("https://geocoding-api.open-meteo.com/v1/search",
                                 params={"name": self._cidade, "count": 1, "language": "pt"})).json()["results"][0]
            d = (await c.get("https://api.open-meteo.com/v1/forecast", params={
                "latitude": lugar["latitude"], "longitude": lugar["longitude"], "timezone": "auto", "forecast_days": 1,
                "current": "temperature_2m,weather_code",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"})).json()
        dia, agora = d["daily"], d["current"]
        return (f"Tempo em {self._cidade}: {round(agora['temperature_2m'])} graus agora. Hoje, "
                f"{_CEU.get(dia['weather_code'][0], 'tempo variável')}, de {round(dia['temperature_2m_min'][0])} a "
                f"{round(dia['temperature_2m_max'][0])} graus, {dia['precipitation_probability_max'][0]}% de chance de chuva.")

    async def _contas_do_dia(self) -> str:
        hoje = self._hoje()
        previsao = await self._consultar("previsao", **{"from": hoje.isoformat(),
                                                        "to": (hoje + timedelta(days=1)).isoformat()})
        grupos: dict[str, list[str]] = {"Atrasadas": [], "Hoje": [], "Amanhã": []}
        for conta in previsao.get("accounts", []):
            for d in conta.get("days", []):
                for i in d.get("items", []):
                    onde = "Atrasadas" if i.get("source") == "overdue" else \
                        "Hoje" if d["date"] == hoje.isoformat() else "Amanhã"
                    v = _dinheiro(i.get("amount"))
                    tipo = "entrada anotada" if v > 0 else "a pagar"
                    grupos[onde].append(f"{visivel(str(i.get('description')))[:60]} ({tipo} {reais(abs(v))})")
        linhas = [f"{nome}: {'; '.join(itens[:6])}" + (f"; e mais {len(itens) - 6}" if len(itens) > 6 else "")
                  for nome, itens in grupos.items() if itens]
        return "Contas. " + (" | ".join(linhas) if linhas else "Nada vence hoje nem amanhã.")

    async def _pendencias(self) -> str:
        tarefas = (await self._consultar("tarefas")).get("tasks", [])
        nomes = [visivel(str(t.get("title")))[:70] for t in tarefas[:3]]
        return f"Pendências abertas: {len(tarefas)}. " + (f"As primeiras: {'; '.join(nomes)}." if nomes else "")

    async def _clientes(self) -> tuple[list[str], float]:
        """O que cada cliente deve hoje: trabalhos prontos e não pagos."""
        frases, total = [], 0.0
        for p in (await self._consultar("projetos")).get("projects", []):
            s = p.get("stats") or {}
            if (v := _dinheiro(s.get("to_receive_amount"))) > 0:
                n = int(s.get("to_receive_jobs") or 0)
                total += v
                frases.append(f"{visivel(str(p.get('name')))[:60]} {reais(v)}, de {n} trabalho{'s' * (n != 1)}")
        return frases, total

    async def _dos_clientes(self) -> str:
        frases, _ = await self._clientes()
        return "Trabalhos prontos que os clientes ainda não pagaram: " + ("; ".join(frases) or "nenhum") + "."

    async def a_receber(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        linhas = []
        if self._financas.get("projetos"):
            frases, total = await self._clientes()
            linhas.append("Clientes devem, por trabalhos prontos e não pagos (valor de agora, é este que vale para "
                          f"\"quanto o cliente me deve\"): {'; '.join(frases) or 'nada'}. Total: {reais(total)}.")
        # As duas listas podem falar do mesmo dinheiro, e o modelo as somava: a segunda só vai se pedida.
        if self._financas.get("receber") and (args.get("previstas") is True or not linhas):
            previstas = (await self._consultar("receber")).get("transactions", [])
            itens = [f"{visivel(str(i.get('description')))[:60]} {reais(_dinheiro(i.get('amount')))} em "
                     f"{_dia(date.fromisoformat(str(i.get('date'))[:10]))}" + (" (atrasado)" if i.get("overdue") else "")
                     for i in previstas if _dinheiro(i.get("amount")) >= 1]
            linhas.append("Entradas anotadas nas finanças para os próximos 30 dias: " + ("; ".join(itens[:10]) or "nenhuma") + ".")
        if len(linhas) == 2:
            linhas.append("As duas listas podem falar do mesmo dinheiro: nunca some uma com a outra nem diga um total geral.")
        linhas.append("Responda só o que foi perguntado, em até 3 frases, sem inventar nada.")
        return Resultado("\n".join(linhas), externo=True)

    async def bom_dia(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        async def tentar(nome: str, parte: Awaitable[str]) -> str:
            try:
                async with asyncio.timeout(20):
                    return await parte
            except Exception as e:
                log.warning("resumo do dia sem %s: %s", nome, type(e).__name__)
                return f"{nome}: não consegui ver agora."
        partes = [tentar("Tempo", self._tempo())]
        if self._financas.get("servidor"):
            partes += [tentar("Contas", self._contas_do_dia())]
            if self._financas.get("projetos"):
                partes.append(tentar("Clientes", self._dos_clientes()))
            partes += [tentar("Pendências", self._pendencias())]
        linhas = await asyncio.gather(*partes)
        linhas += [f"Preço: {n}" for n in self._novidades()]
        return Resultado("Cumprimente e conte isto em até 7 frases curtas, na ordem, sem inventar nada:\n"
                         + "\n".join(linhas), externo=True)

    async def comprar(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        valor = numero(args.get("valor"))
        if not valor:
            raise ErroDeFerramenta("Falta o valor. Pergunte quanto custa.")
        parcelas = inteiro(args, "parcelas", 1, 36) if args.get("parcelas") else 1
        item = texto(args, "item", 200, padrao="a compra")
        hoje = self._hoje()
        contas = (await self._consultar("contas")).get("accounts", [])
        livre = {c["id"]: _dinheiro(c.get("free_balance", c.get("balance"))) for c in contas if c.get("type") in _GASTAR}
        if not livre:
            raise ErroDeFerramenta("Não achei conta corrente nem carteira.")
        previsao, mes = await asyncio.gather(
            self._consultar("previsao", **{"from": hoje.isoformat(), "to": (hoje + timedelta(days=OLHAR_DIAS)).isoformat(),
                                           "account_ids": list(livre)}), self._consultar("mes"))
        serie = somar_previsao(livre, previsao, hoje)
        conclusao, _, _ = avaliar(valor, parcelas, serie)
        menor, quando = min((s, d) for d, s in serie)
        em = f" em {parcelas} parcelas de {reais(valor / parcelas)}" if parcelas > 1 else " à vista"
        linhas = [f"Compra: {visivel(item)}, {reais(valor)}{em}.", f"Comece a resposta com esta frase, sem mudar o sentido: \"{conclusao}\"",
                  f"Saldo livre hoje: {reais(serie[0][1])}. Sem a compra, o menor nos próximos {OLHAR_DIAS} dias seria "
                  f"{reais(menor)}, em {_dia(quando)}, já com contas e entradas previstas."]
        guardado = sum(_dinheiro(c.get("balance")) - livre[c["id"]] for c in contas if c["id"] in livre)
        if guardado > 0:
            linhas.append(f"Fora dessa conta: {reais(guardado)} já separados para as metas, nas caixinhas.")
        palavras = {p for p in re.findall(r"\w{4,}", simples(item))}
        for o in mes.get("budgets", []):
            if palavras & set(re.findall(r"\w{4,}", simples(str(o.get("name"))))):
                linhas.append(f"Orçamento de {visivel(str(o.get('name')))}: restam {reais(_dinheiro(o.get('remaining')))} "
                              "neste mês.")
        linhas.append("No máximo mais 2 frases, só com esses números.")
        return Resultado("\n".join(linhas), externo=True)

    def ferramentas(self) -> list[Ferramenta]:
        lista = [Ferramenta(
            nome="resumo_do_dia",
            descricao="Tempo, contas e pendências de hoje. Use sempre que a pessoa disser \"bom dia\", e só nesse caso ou "
                      "se ela pedir o resumo do dia.",
            parametros=objeto({}), executar=self.bom_dia, risco=Risco.LEITURA, grupo="rotina", limite_s=45,
            privada=True)]
        if self._financas.get("servidor"):
            lista.append(Ferramenta(
                nome="posso_comprar",
                descricao="Diz se uma compra cabe no dinheiro da pessoa, olhando saldo e contas previstas. Use quando ela "
                          "perguntar se pode comprar ou gastar. Sem o valor, pergunte antes.",
                parametros=objeto({
                    "item": {"type": "string", "description": "O que é"},
                    "valor": {"type": "number", "description": "Preço total em reais"},
                    "parcelas": {"type": "integer", "description": "Só se for parcelado"},
                }, ["item", "valor"]),
                executar=self.comprar, risco=Risco.LEITURA, grupo="rotina", limite_s=60, privada=True))
            if self._financas.get("projetos") or self._financas.get("receber"):
                lista.append(Ferramenta(
                    nome="a_receber",
                    descricao="Quanto a pessoa tem a receber: o que cada cliente deve e as entradas previstas. Use sempre "
                              "que ela perguntar o que tem para receber ou quanto um cliente deve.",
                    parametros=objeto({"previstas": {"type": "boolean", "description": "true só se ela falar em salário, "
                                       "entradas previstas ou lançamentos das finanças"}}, []),
                    executar=self.a_receber, risco=Risco.LEITURA, grupo="rotina", limite_s=45,
                    privada=True))
        return lista
