"""Limpeza do que a transcrição devolve: tira a palavra de ativação e descarta texto inventado."""

from __future__ import annotations

import re
import unicodedata
import zlib
from difflib import SequenceMatcher

# Como os modelos costumam escrever os nomes quando erram.
_COMO_SAI = {
    "sputnik": ("escutinique", "escutenique", "esputinique", "sputinique", "spooknick", "espotenic",
                "esputinic", "isputinique", "sputinic", "esputnik", "putinique", "esputinico"),
    "jarvis": ("jarbas", "djarvis", "jarves"),
}
_CHAMADOS = {"ei", "hey", "hei", "oi", "ok", "ola", "rei", "e", "ai", "o"}
CHAMOU = 0.75        # semelhança a partir da qual foi o nome
_PALAVRA = re.compile(r"[\w'-]+")

# Frases que o Whisper aprendeu de legendas e inventa quando não há fala.
_SEMPRE_INVENTADO = (
    "amara.org", "legendas pela", "legendado por", "inscreva-se", "obrigado por assistir",
    "obrigada por assistir", "acesse o nosso site", "deixe o seu like", "www.",
)
_INVENTADO_SE_DUVIDOSO = {
    "e ai", "tchau", "obrigado", "obrigada", "ate a proxima", "ate mais", "atencao", "musica",
    "see you", "see ya", "thank you", "you", "bye",
}


def simples(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in sem_acento if not unicodedata.combining(c)).strip(" .,!?…-\n")


def _parecido(palavra: str, nomes: tuple[str, ...]) -> float:
    palavra = simples(palavra).replace("-", "")
    formas = [f for n in nomes for f in (simples(n), *_COMO_SAI.get(simples(n), ()))]
    return max((SequenceMatcher(None, palavra, f).ratio() for f in formas), default=0.0)


_ORDEM = re.compile(
    r"^(?:(?:ta|ok|agora|entao|e|ai|pode|beleza|nao|por favor)[ ,]+)*"
    r"(?:abr(?:e|a|ir)|fech(?:a|e|ar)|aument(?:a|e|ar)|diminu(?:i|a|ir)|abaix(?:a|e|ar)|pesquis(?:a|e|ar)"
    r"|cronometr(?:a|e|ar)|paus(?:a|e|ar)|(?:colo(?:ca|que|car)|bota|deixa) o volume"
    r"|(?:liga|inicia|para|encerra) (?:o|um) (?:timer|cronometro|temporizador))\b"
)


def e_ordem(texto: str) -> bool:
    """Começa por um pedido claro ao computador?"""
    return bool(_ORDEM.match(simples(texto)))


def mais_parecida(texto: str, nomes: tuple[str, ...]) -> tuple[float, str]:
    """A palavra mais parecida com o nome no começo da fala. "Alô, Sputnik" às vezes sai "A Lowe
    Sputnik", e o nome às vezes sai partido em dois."""
    palavras = [p.group() for p in _PALAVRA.finditer(texto)][:6]
    juntas = [re.sub(r"\W", "", j) for i, p in enumerate(palavras[:5]) for j in (p, "".join(palavras[i:i + 2]))]
    return max(((_parecido(j, nomes), j) for j in juntas), default=(0.0, ""))


def tirar_nome(texto: str, nomes: tuple[str, ...], ativou: bool) -> str:
    """Tira a palavra de ativação do começo.

    Com `ativou`, o nome foi dito com certeza e o áudio inclui um pedaço de antes dele: fica o trecho
    mais parecido, e tudo até ali vai fora, porque o que veio antes não era com o assistente.
    """
    palavras = list(_PALAVRA.finditer(texto))
    corte, melhor = 0, 0.65 if ativou else 0.75
    for i, m in enumerate(palavras[:10]):
        if not ativou and any(simples(p.group()) not in _CHAMADOS for p in palavras[:i]):
            break
        # O nome às vezes sai partido em dois: "Spook Nick".
        for fim in palavras[i:i + 2]:
            nota = _parecido(re.sub(r"\W", "", texto[m.start():fim.end()]), nomes)
            if nota > melhor:
                corte, melhor = fim.end(), nota
    resto = texto[corte:].strip(" \n,.;:!?…-") if corte else texto.strip()
    if corte and not resto and (ola := re.search(r"\b(bom dia|boa tarde|boa noite)\b", texto[:corte], re.I)):
        return ola[1].capitalize()      # "Bom dia, Sputnik": o pedido veio antes do nome
    if corte and (fim := re.search(r"[?!.]+\s*$", texto)) and resto:
        resto += fim.group().strip()
    return resto[:1].upper() + resto[1:]


def inventado(texto: str, confianca: float, minima: float, dica: str = "") -> bool:
    """Verdadeiro para texto que não merece confiança."""
    limpo = simples(texto)
    if not re.search(r"\w", limpo) or confianca < minima:
        return True
    if any(p in limpo for p in _SEMPRE_INVENTADO):
        return True
    if limpo in _INVENTADO_SE_DUVIDOSO and confianca < -0.4:
        return True
    if len(limpo.split()) >= 3 and limpo in simples(dica):
        return True  # repetiu a lista de palavras esperadas
    dados = limpo.encode()
    return len(dados) > 60 and len(dados) / len(zlib.compress(dados)) > 2.4  # em laço
