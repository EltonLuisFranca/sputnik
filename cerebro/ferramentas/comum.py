"""Validação de argumentos e textos que voltam ao modelo ou vão para a confirmação."""

from __future__ import annotations

import unicodedata
from typing import Any

from cerebro.contratos import ErroDeFerramenta


def objeto(propriedades: dict[str, Any], obrigatorios: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": propriedades,
        "required": list(propriedades) if obrigatorios is None else obrigatorios,
        "additionalProperties": False,
    }


def texto(args: dict[str, Any], nome: str, maximo: int = 4096, padrao: str | None = None) -> str:
    valor = args.get(nome)
    if valor is None or valor == "":
        if padrao is not None:
            return padrao
        raise ErroDeFerramenta(f"Falta o argumento '{nome}'.")
    if not isinstance(valor, str):
        raise ErroDeFerramenta(f"O argumento '{nome}' precisa ser um texto.")
    if "\0" in valor:
        raise ErroDeFerramenta(f"O argumento '{nome}' tem um caractere nulo.")
    if len(valor) > maximo:
        raise ErroDeFerramenta(f"O argumento '{nome}' passa de {maximo} caracteres.")
    return valor


def opcao(args: dict[str, Any], nome: str, validas: tuple[str, ...]) -> str:
    valor = args.get(nome)
    if valor not in validas:
        raise ErroDeFerramenta(f"'{nome}' precisa ser um destes: {', '.join(validas)}.")
    return valor


def inteiro(args: dict[str, Any], nome: str, minimo: int, maximo: int) -> int:
    valor = args.get(nome)
    if isinstance(valor, bool) or not isinstance(valor, int | float) or valor != valor:
        raise ErroDeFerramenta(f"O argumento '{nome}' precisa ser um número de {minimo} a {maximo}.")
    if not minimo <= valor <= maximo:
        raise ErroDeFerramenta(f"'{nome}' precisa ficar entre {minimo} e {maximo}.")
    return int(valor)


def cortar(conteudo: str, maximo: int) -> str:
    if len(conteudo) <= maximo:
        return conteudo
    return f"{conteudo[:maximo]}\n[cortei aqui: mostrei {maximo} de {len(conteudo)} caracteres]"


def visivel(conteudo: str, linhas: bool = False) -> str:
    """Troca caracteres invisíveis ou que mudam a ordem do texto pelo código deles, para a
    confirmação mostrar o que está mesmo ali. Com `linhas`, mantém quebra de linha e tabulação."""
    return "".join(
        c
        if (linhas and c in "\n\t")
        or c == " "
        or unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp", "Zs")
        else f"⟨U+{ord(c):04X}⟩"
        for c in conteudo
    )


def tamanho(quantos: float) -> str:
    for unidade in ("B", "KB", "MB", "GB"):
        if quantos < 1024:
            return f"{quantos:.0f} {unidade}" if unidade == "B" else f"{quantos:.1f} {unidade}"
        quantos /= 1024
    return f"{quantos:.1f} TB"
