"""Separa o que o modelo diz do que ele não deveria mostrar.

Modelos pequenos às vezes escrevem a chamada de ferramenta como texto, e às vezes o raciocínio
junto. A pessoa não pode ver nem ouvir nenhum dos dois.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Chamada:
    nome: str
    argumentos: dict[str, Any] = field(default_factory=dict)


# Marcas que só embrulham uma chamada: somem, e o JSON de dentro é tratado à parte.
_EMBRULHOS = ("<tool_call>", "</tool_call>", "<tool_calls>", "</tool_calls>", "<function_call>",
              "</function_call>", "<function-call>", "</function-call>", "<tools>", "</tools>",
              "</think>")
_FUNCAO = re.compile(r"<function=([\w.-]+)>(.*?)(?:</function>|$)", re.S)
_PARAMETRO = re.compile(r"<parameter=([\w.-]+)>\n?(.*?)\n?(?:</parameter>|(?=<parameter=)|$)", re.S)


class Separador:
    def __init__(self, nomes: Iterable[str] = ()):
        self._nomes = set(nomes)
        self._b = ""
        self._disse = False
        self.chamadas: list[Chamada] = []
        self.malformada = False
        nomes_re = "|".join(re.escape(n) for n in sorted(self._nomes, key=len, reverse=True))
        self._literais = ["<think>", "<function_response>", "<tool_response>", "<function=", "```", *_EMBRULHOS, *(n + "(" for n in self._nomes)]
        self._marca = re.compile(
            "|".join([r"(?P<pensa><think>|<function_response>|<tool_response>)", r"(?P<funcao><function=)", r"(?P<bloco>```)",
                      "(?P<embrulho>" + "|".join(map(re.escape, _EMBRULHOS)) + ")", r"(?P<json>(?:\[\s*)?\{)"]
                     + ([rf"(?P<python>(?<![\w.])(?:{nomes_re})\()"] if nomes_re else [])))

    def alimentar(self, pedaco: str) -> str:
        self._b += pedaco
        return self._andar(fim=False)

    def terminar(self) -> str:
        return self._andar(fim=True)

    def _andar(self, fim: bool) -> str:
        saida = []
        while self._b:
            m = self._marca.search(self._b)
            if not m:
                corte = len(self._b) if fim else self._seguro()
                saida.append(self._b[:corte])
                self._b = self._b[corte:]
                break
            saida.append(self._b[:m.start()])
            self._b = self._b[m.start():]
            usado, visivel = getattr(self, "_" + (m.lastgroup or ""))(m.group(), fim)
            if usado == 0:      # falta o resto: espera
                break
            saida.append(visivel)
            self._b = self._b[usado:]
        texto = "".join(saida)
        if not self._disse:
            texto = texto.lstrip()
            self._disse = bool(texto)
        return texto

    def _seguro(self) -> int:
        """Até onde dá para mostrar sem cortar uma marca que pode estar começando."""
        b = self._b
        guarda = len(b) - len(re.sub(r"\[\s*$", "", b))
        for lit in self._literais:
            for k in range(min(len(lit) - 1, len(b)), guarda, -1):
                if b.endswith(lit[:k]):
                    guarda = k
                    break
        return len(b) - guarda

    # Cada tratador devolve (quantos caracteres consumiu, o que mostrar). Zero: precisa de mais texto.

    def _pensa(self, marca: str, fim: bool) -> tuple[int, str]:
        """Raciocínio, ou um resultado de ferramenta que o modelo escreveu por conta própria."""
        fecha = marca.replace("<", "</")
        i = self._b.find(fecha)
        if i >= 0:
            return i + len(fecha), ""
        return (len(self._b), "") if fim else (0, "")

    def _embrulho(self, marca: str, _: bool) -> tuple[int, str]:
        return len(marca), ""

    def _funcao(self, _: str, fim: bool) -> tuple[int, str]:
        if "</function>" not in self._b and not fim:
            return 0, ""
        m = _FUNCAO.match(self._b)
        if not m:
            self.malformada = True
            return len(self._b), ""
        argumentos = {}
        for nome, valor in _PARAMETRO.findall(m[2]):
            try:
                argumentos[nome] = json.loads(valor)
            except ValueError:
                argumentos[nome] = valor
        self.chamadas.append(Chamada(m[1], argumentos))
        return m.end(), ""

    def _bloco(self, _: str, fim: bool) -> tuple[int, str]:
        i = self._b.find("```", 3)
        if i < 0 and not fim:
            return 0, ""
        usado = len(self._b) if i < 0 else i + 3
        inteiro = self._b[:usado]
        dentro = re.sub(r"^```[\w-]*\s*|\s*```$", "", inteiro)
        achadas = self._ler_json(dentro)
        if achadas:
            self.chamadas += achadas
            return usado, ""
        return usado, self._ou_malformada(inteiro)

    def _json(self, _: str, fim: bool) -> tuple[int, str]:
        tamanho = _fechamento(self._b)
        if tamanho == 0:
            if not fim:
                return 0, ""
            return len(self._b), self._ou_malformada(self._b)
        inteiro = self._b[:tamanho]
        achadas = self._ler_json(inteiro)
        if achadas:
            self.chamadas += achadas
            return tamanho, ""
        return tamanho, self._ou_malformada(inteiro)

    def _python(self, marca: str, fim: bool) -> tuple[int, str]:
        tamanho = _fechamento(self._b, "(", ")")
        if tamanho == 0:
            return (len(self._b), self._b) if fim else (0, "")
        inteiro = self._b[:tamanho]
        try:
            no = ast.parse(inteiro, mode="eval").body
            if not isinstance(no, ast.Call) or len(no.args) > 1:
                raise ValueError
            argumentos = ast.literal_eval(no.args[0]) if no.args else {}
            argumentos |= {k.arg: ast.literal_eval(k.value) for k in no.keywords if k.arg}
        except (ValueError, SyntaxError, TypeError):
            return tamanho, inteiro
        self.chamadas.append(Chamada(marca[:-1], argumentos))
        return tamanho, ""

    def _ler_json(self, texto: str) -> list[Chamada]:
        try:
            dado = json.loads(texto)
        except (ValueError, RecursionError):
            return []
        itens = dado if isinstance(dado, list) else [dado]
        achadas = [c for c in map(self._chamada, itens) if c]
        return achadas if len(achadas) == len(itens) else []

    def _chamada(self, d: Any) -> Chamada | None:
        if not isinstance(d, dict):
            return None
        if isinstance(d.get("function"), dict):
            d = d["function"]
        nome = next((d[k] for k in ("name", "function", "tool", "tool_name") if isinstance(d.get(k), str)), None)
        chave = next((k for k in ("arguments", "parameters", "args") if k in d), None)
        if nome is None or (chave is None and nome not in self._nomes):
            return None
        argumentos = d.get(chave) if chave else {}
        if isinstance(argumentos, str):
            try:
                argumentos = json.loads(argumentos)
            except ValueError:
                return None
        return Chamada(nome, argumentos or {}) if isinstance(argumentos or {}, dict) else None

    def _ou_malformada(self, texto: str) -> str:
        """Parecia chamada, mas não deu para ler: esconde e avisa. Senão, era texto mesmo."""
        if re.search(r'"(name|function|tool|tool_name|arguments)"\s*:', texto) and any(
                f'"{n}"' in texto for n in self._nomes):
            self.malformada = True
            return ""
        return texto


def _fechamento(texto: str, abre: str = "[{", fecha: str = "]}") -> int:
    """Tamanho do trecho equilibrado no começo de `texto`, ou 0 se ainda não fechou."""
    fundo, aspas, i = 0, "", 0
    simples = abre == "("
    while i < len(texto):
        c = texto[i]
        if aspas:
            if c == "\\":
                i += 1
            elif c == aspas:
                aspas = ""
        elif c == '"' or (simples and c == "'"):
            aspas = c
        elif c in abre:
            fundo += 1
        elif c in fecha:
            fundo -= 1
            if fundo == 0:
                return i + 1
        i += 1
    return 0
