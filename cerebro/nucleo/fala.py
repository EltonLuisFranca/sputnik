"""Prepara o texto para ser ouvido: por frases, sem símbolos, endereços nem código."""

from __future__ import annotations

import re

_BLOCO = re.compile(r"```.*?(?:```|$)", re.S)
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"\b(?:[a-z][a-z0-9+.-]*://|www\.|mailto:)\S+", re.I)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2190-\u21FF\u2B00-\u2BFF\ufe0f\u200d]")
_FIM = re.compile(r"(?<=[.!?…:;])[\"')\]]*\s+|\n+")
# Um ponto que não termina frase.
_ABREVIACAO = re.compile(r"(?:\b(?:sr|sra|dr|dra|prof|av|etc|ex|nº|n|p|pág|art|obs|vs)|\b\w)\.$|^\s*\d+\.$", re.I)


def limpar(texto: str) -> str:
    texto = _BLOCO.sub(" ", texto)
    texto = _LINK.sub(r"\1", texto)
    texto = _URL.sub(" ", texto)
    texto = re.sub(r"`([^`]*)`", lambda m: m[1] if re.fullmatch(r"[\w\s-]+", m[1]) else " ", texto)
    texto = re.sub(r"^\s*(?:#{1,6}|>|[-*+•]|\d+[.)])\s+", "", texto, flags=re.M)
    texto = re.sub(r"[*_~|#<>{}\[\]\\^=]+", " ", texto)
    texto = _EMOJI.sub(" ", texto)
    texto = re.sub(r"\(\s*\)", " ", texto)
    texto = re.sub(r"\s+", " ", texto)
    texto = re.sub(r"\s+([.,;:!?…])", r"\1", texto).strip()
    return texto if re.search(r"\w", texto) else ""


class Frases:
    """Corta o texto que vai chegando em frases prontas para falar."""

    def __init__(self) -> None:
        self._b = ""

    def alimentar(self, pedaco: str) -> list[str]:
        self._b += pedaco
        return self._cortar(fim=False)

    def terminar(self) -> list[str]:
        return self._cortar(fim=True)

    def _cortar(self, fim: bool) -> list[str]:
        prontas, inicio, busca = [], 0, 0
        while m := _FIM.search(self._b, busca):
            busca = m.end()
            trecho = self._b[inicio:m.start()]
            if trecho.count("```") % 2 or ("\n" not in m[0] and _ABREVIACAO.search(trecho)):
                continue
            prontas.append(trecho)
            inicio = m.end()
        self._b = self._b[inicio:]
        if fim:
            prontas.append(self._b)
            self._b = ""
        return [f for f in map(limpar, prontas) if f]
