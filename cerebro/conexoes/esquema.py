"""Confere argumentos contra o JSON Schema de uma ação e o resume para um modelo pequeno.

Cobre o que servidores usam de fato. O resto (condicionais, padrões) fica com o servidor, que valida
de novo e devolve o erro ao modelo.
"""

from __future__ import annotations

import re
from typing import Any

TIPOS = {
    "string": "texto", "integer": "inteiro", "number": "número", "boolean": "true ou false",
    "array": "lista", "object": "objeto", "null": "nulo",
}


def _resolver(esquema: Any, raiz: dict[str, Any]) -> dict[str, Any]:
    for _ in range(10):
        ref = esquema.get("$ref") if isinstance(esquema, dict) else None
        if not isinstance(ref, str) or not ref.startswith("#/"):
            break
        alvo: Any = raiz
        for parte in ref[2:].split("/"):
            alvo = alvo.get(parte.replace("~1", "/").replace("~0", "~")) if isinstance(alvo, dict) else None
        esquema = alvo
    return esquema if isinstance(esquema, dict) else {}


def _tipos(esquema: dict[str, Any]) -> list[str]:
    tipo = esquema.get("type")
    return tipo if isinstance(tipo, list) else [tipo] if isinstance(tipo, str) else []


def _eh(valor: Any, tipo: str) -> bool:
    if tipo in ("integer", "number"):
        if isinstance(valor, bool) or not isinstance(valor, (int, float)):
            return False
        return tipo == "number" or float(valor).is_integer()
    classes = {"string": str, "boolean": bool, "array": list, "object": dict, "null": type(None)}
    return tipo not in classes or isinstance(valor, classes[tipo])


def conferir(valor: Any, esquema: Any, raiz: dict[str, Any] | None = None, onde: str = "") -> list[str]:
    """Lista de problemas em português. Vazia quando está certo."""
    raiz = raiz if raiz is not None else esquema
    esquema = _resolver(esquema, raiz)
    nome = f"'{onde}'" if onde else "os argumentos"

    for alternativas in (esquema.get("anyOf"), esquema.get("oneOf")):
        if isinstance(alternativas, list) and alternativas:
            tentativas = [conferir(valor, a, raiz, onde) for a in alternativas]
            if all(tentativas):
                return min(tentativas, key=len)

    tipos = _tipos(esquema)
    if tipos and not any(_eh(valor, t) for t in tipos):
        return [f"{nome} deve ser {' ou '.join(TIPOS.get(t, t) for t in tipos)}"]
    if isinstance(esquema.get("enum"), list) and valor not in esquema["enum"]:
        return [f"{nome} deve ser um destes: {', '.join(map(str, esquema['enum']))}"]
    if "const" in esquema and valor != esquema["const"]:
        return [f"{nome} deve ser {esquema['const']}"]

    problemas: list[str] = []
    if isinstance(valor, str):
        if len(valor) < esquema.get("minLength", 0):
            problemas.append(f"{nome} está curto demais ou vazio")
        if len(valor) > esquema.get("maxLength", len(valor)):
            problemas.append(f"{nome} passa de {esquema['maxLength']} caracteres")
        if esquema.get("format") == "date" and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", valor):
            problemas.append(f"{nome} deve ser uma data no formato AAAA-MM-DD")
    elif isinstance(valor, (int, float)) and not isinstance(valor, bool):
        if valor < esquema.get("minimum", valor):
            problemas.append(f"{nome} deve ser no mínimo {esquema['minimum']}")
        if valor > esquema.get("maximum", valor):
            problemas.append(f"{nome} deve ser no máximo {esquema['maximum']}")
    elif isinstance(valor, list):
        for i, item in enumerate(valor):
            problemas += conferir(item, esquema.get("items") or {}, raiz, f"{onde}[{i}]")
    elif isinstance(valor, dict):
        campos = esquema.get("properties") or {}
        for falta in esquema.get("required") or []:
            if falta not in valor:
                problemas.append(f"falta '{_caminho(onde, falta)}'")
        for chave, item in valor.items():
            if chave in campos:
                problemas += conferir(item, campos[chave], raiz, _caminho(onde, chave))
            elif campos and not esquema.get("additionalProperties"):
                # Muitos servidores ignoram calados um nome errado: melhor o modelo saber.
                problemas.append(
                    f"'{_caminho(onde, chave)}' não existe; os nomes são: {', '.join(campos)}"
                )
    return problemas


def _caminho(onde: str, nome: str) -> str:
    return f"{onde}.{nome}" if onde else nome


def resumir(esquema: dict[str, Any], max_opcionais: int = 12) -> str:
    campos = esquema.get("properties") or {}
    if not campos:
        return "  sem argumentos"
    obrigatorios = [c for c in esquema.get("required") or [] if c in campos]
    opcionais = [c for c in campos if c not in obrigatorios]
    linhas = []
    for titulo, nomes in (("obrigatório", obrigatorios), ("opcional", opcionais[:max_opcionais])):
        linhas += [f"  {titulo} {n}: {_resumir_campo(campos[n], esquema)}" for n in nomes]
    if len(opcionais) > max_opcionais:
        linhas.append(f"  outros opcionais: {', '.join(opcionais[max_opcionais:])}")
    return "\n".join(linhas)


def _resumir_campo(campo: Any, raiz: dict[str, Any]) -> str:
    campo = _resolver(campo, raiz)
    descricao = str(campo.get("description") or "")
    for alternativa in campo.get("anyOf") or campo.get("oneOf") or []:
        alternativa = _resolver(alternativa, raiz)
        if _tipos(alternativa) != ["null"]:
            campo = alternativa
            break
    if isinstance(campo.get("enum"), list):
        texto = "um de " + ", ".join(str(v) for v in campo["enum"][:15] if v is not None)
    else:
        texto = " ou ".join(TIPOS.get(t, t) for t in _tipos(campo) if t != "null") or "qualquer valor"
        if campo.get("format") == "date":
            texto += " AAAA-MM-DD"
        if texto == "lista":
            texto += f" de {_resumir_campo(campo.get('items') or {}, raiz)}"
    return f"{texto} ({encurtar(descricao, 100)})" if descricao else texto


def encurtar(texto: str, limite: int) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"
