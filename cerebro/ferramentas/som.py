"""Troca o microfone e a saída de som padrão, como o painel de som do sistema faria.

    [ferramentas.som]           # como a pessoa chama cada aparelho
    "fone" = "parte do nome que o sistema mostra"
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco

from .comum import objeto, opcao, texto, visivel
from .processos import rodar
from .programas import simples

_TIPOS = {"microfone": ("source", "Microfone"), "saida": ("sink", "Saída de som")}
_CHAMADOS = {"monitor": "hdmi", "tv": "hdmi", "televisao": "hdmi", "tela": "hdmi", "webcam": "camera"}
_SOBRAS = re.compile(r"\b(?:Analog|Digital|Stereo|Mono|Audio Controller)\b")
_VAZIAS = {"o", "a", "do", "da", "de", "no", "na", "pro", "pra", "para", "som", "microfone", "saida", "audio", "caixa"}


@dataclass(frozen=True)
class Aparelho:
    id: str
    nome: str
    em_uso: bool


async def _pactl(*argumentos: str) -> str:
    saida = await rodar(["pactl", *argumentos], limite_s=5)
    if saida.codigo:
        raise ErroDeFerramenta("O sistema de som não respondeu.")
    return saida.texto


async def aparelhos(tipo: str) -> list[Aparelho]:
    qual = _TIPOS[tipo][0]
    padrao = (await _pactl(f"get-default-{qual}")).strip()
    try:
        lista = json.loads(await _pactl("-f", "json", "list", f"{qual}s"))
    except ValueError:
        raise ErroDeFerramenta("O sistema de som respondeu algo que não entendi.") from None
    saem = []
    for a in lista:
        entradas = a.get("ports") or []
        desligado = entradas and all(p.get("availability") == "not available" for p in entradas)
        if (a.get("properties") or {}).get("device.class") == "monitor" or a["name"].startswith("sputnik") \
                or desligado and a["name"] != padrao:
            continue
        nome = " ".join(_SOBRAS.sub("", str(a.get("description") or a["name"])).split())
        saem.append(Aparelho(a["name"], visivel(nome)[:80], a["name"] == padrao))
    return saem


def achar(pedido: str, lista: list[Aparelho], apelidos: dict[str, str]) -> Aparelho | None:
    pedido = simples(pedido)
    for apelido, nome in apelidos.items():
        if re.search(rf"\b{re.escape(simples(apelido))}\b", pedido):
            pedido = simples(nome)
            break
    palavras = [_CHAMADOS.get(p, p) for p in re.findall(r"\w+", pedido) if p not in _VAZIAS]

    def nota(a: Aparelho) -> float:
        partes = re.findall(r"\w+", simples(a.nome))
        # O nome falado chega escrito como soa: vale o parecido.
        return sum(n for p in palavras if (n := max(SequenceMatcher(None, p, x).ratio() for x in partes)) >= 0.7)
    notas = sorted(((nota(a), a) for a in lista), key=lambda n: -n[0])
    if not notas or not notas[0][0] or len(notas) > 1 and notas[1][0] == notas[0][0]:
        return None
    return notas[0][1]


def criar(config: dict[str, Any]) -> list[Ferramenta]:
    apelidos = {str(k): str(v) for k, v in (config.get("som") or {}).items()}

    async def executar(args: dict[str, Any], ctx: Contexto) -> Resultado:
        tipo = opcao(args, "tipo", tuple(_TIPOS))
        lista = await aparelhos(tipo)
        qual, titulo = _TIPOS[tipo]
        nomes = "; ".join(a.nome + (" (em uso)" if a.em_uso else "") for a in lista) or "nenhum"
        if opcao(args, "acao", ("listar", "trocar")) == "listar":
            return Resultado(f"{titulo}: {nomes}.")
        alvo = achar(texto(args, "aparelho", 100), lista, apelidos)
        if not alvo:
            raise ErroDeFerramenta(f"Não sei qual aparelho é esse. Há: {nomes}. Pergunte qual a pessoa quer.")
        if not alvo.em_uso:
            await _pactl(f"set-default-{qual}", alvo.id)
            for _ in range(20):         # o sistema leva um instante para aplicar
                if (await _pactl(f"get-default-{qual}")).strip() == alvo.id:
                    break
                await asyncio.sleep(0.1)
            else:
                raise ErroDeFerramenta(f"O sistema não aceitou trocar para {alvo.nome}.")
        return Resultado(f"{titulo} em uso agora: {alvo.nome}.")

    return [Ferramenta(
        nome="aparelho_de_som",
        descricao="Troca ou mostra o microfone (entrada de áudio) e a saída de som (fone, caixa, monitor) do computador. "
                  "Não muda o volume.",
        parametros=objeto({
            "acao": {"type": "string", "enum": ["trocar", "listar"]},
            "tipo": {"type": "string", "enum": list(_TIPOS)},
            "aparelho": {"type": "string", "description": "Como a pessoa chamou. Só para trocar"},
        }, ["acao", "tipo"]),
        executar=executar, risco=Risco.REVERSIVEL, grupo="sistema", limite_s=20, recurso=lambda a: "som",
        descrever=lambda a: ("Trocar aparelho de som", f"{a.get('tipo')}: {visivel(str(a.get('aparelho') or ''))}"))]
