"""Prepara o texto para ser falado: tira Markdown, endereços e código, e escreve por extenso o que
a voz leria mal (números, datas, horas, dinheiro, medidas)."""

from __future__ import annotations

import re
import unicodedata

_UNIDADES = (
    "zero um dois três quatro cinco seis sete oito nove dez onze doze treze catorze quinze "
    "dezesseis dezessete dezoito dezenove"
).split()
_DEZENAS = ". . vinte trinta quarenta cinquenta sessenta setenta oitenta noventa".split()
_CENTENAS = (
    ". cento duzentos trezentos quatrocentos quinhentos seiscentos setecentos oitocentos novecentos"
).split()
_ESCALAS = (("", ""), ("mil", "mil"), ("milhão", "milhões"), ("bilhão", "bilhões"),
            ("trilhão", "trilhões"))
_MESES = (
    "janeiro fevereiro março abril maio junho julho agosto setembro outubro novembro dezembro"
).split()
_ORDINAIS = (
    ("", "primeiro", "segundo", "terceiro", "quarto", "quinto", "sexto", "sétimo", "oitavo",
     "nono"),
    ("", "décimo", "vigésimo", "trigésimo", "quadragésimo", "quinquagésimo", "sexagésimo",
     "septuagésimo", "octogésimo", "nonagésimo"),
)
_MOEDAS = {  # singular, plural, centavo, centavos, feminino
    "R$": ("real", "reais", "centavo", "centavos", False),
    "US$": ("dólar", "dólares", "centavo", "centavos", False),
    "$": ("dólar", "dólares", "centavo", "centavos", False),
    "€": ("euro", "euros", "centavo", "centavos", False),
    "£": ("libra", "libras", "centavo", "centavos", True),
}
_MEDIDAS = {
    "°C": ("grau", "graus"), "ºC": ("grau", "graus"), "°": ("grau", "graus"),
    "km/h": ("quilômetro por hora", "quilômetros por hora"),
    "km": ("quilômetro", "quilômetros"), "cm": ("centímetro", "centímetros"),
    "mm": ("milímetro", "milímetros"), "m²": ("metro quadrado", "metros quadrados"),
    "m": ("metro", "metros"), "kg": ("quilo", "quilos"), "g": ("grama", "gramas"),
    "mg": ("miligrama", "miligramas"), "ml": ("mililitro", "mililitros"),
    "L": ("litro", "litros"), "l": ("litro", "litros"),
    "TB": ("terabyte", "terabytes"), "GB": ("gigabyte", "gigabytes"),
    "MB": ("megabyte", "megabytes"), "KB": ("quilobyte", "quilobytes"),
    "kB": ("quilobyte", "quilobytes"), "TiB": ("terabyte", "terabytes"),
    "GiB": ("gigabyte", "gigabytes"), "MiB": ("megabyte", "megabytes"),
    "Mbps": ("megabit por segundo", "megabits por segundo"),
    "GHz": ("giga-hertz", "giga-hertz"), "MHz": ("mega-hertz", "mega-hertz"),
    "Hz": ("hertz", "hertz"), "kWh": ("quilowatt-hora", "quilowatts-hora"),
    "W": ("watt", "watts"), "V": ("volt", "volts"), "ms": ("milissegundo", "milissegundos"),
    "s": ("segundo", "segundos"), "min": ("minuto", "minutos"),
}


def _ate_mil(n: int, feminino: bool) -> str:
    if n == 100:
        return "cem"
    partes = []
    if n >= 100:
        centena = _CENTENAS[n // 100]
        partes.append(centena[:-2] + "as" if feminino and n >= 200 else centena)
        n %= 100
    if n >= 20:
        partes.append(_DEZENAS[n // 10])
        n %= 10
    if n:
        partes.append({1: "uma", 2: "duas"}.get(n, _UNIDADES[n]) if feminino else _UNIDADES[n])
    return " e ".join(partes)


def extenso(n: int, feminino: bool = False) -> str:
    if n < 0:
        return "menos " + extenso(-n, feminino)
    if n == 0:
        return "zero"
    if n >= 1000 ** len(_ESCALAS):
        return digitos(str(n))
    grupos = []
    resto = n
    while resto:
        resto, grupo = divmod(resto, 1000)
        grupos.append(grupo)
    partes = []
    for i in reversed(range(len(grupos))):
        if not (g := grupos[i]):
            continue
        if i == 0:
            partes.append(_ate_mil(g, feminino))
        elif i == 1:
            partes.append("mil" if g == 1 else f"{_ate_mil(g, feminino)} mil")
        else:
            partes.append(f"{_ate_mil(g, False)} {_ESCALAS[i][g > 1]}")
    ultimo = next(g for g in grupos if g)
    if len(partes) > 1 and (ultimo < 100 or ultimo % 100 == 0):
        return " ".join(partes[:-1]) + " e " + partes[-1]
    return " ".join(partes)


def digitos(texto: str) -> str:
    return " ".join(_UNIDADES[int(c)] for c in texto if c.isascii() and c.isdigit())


def ordinal(n: int, feminino: bool = False) -> str:
    if not 0 < n < 100:
        return extenso(n, feminino)
    partes = [p for p in (_ORDINAIS[1][n // 10], _ORDINAIS[0][n % 10]) if p]
    return " ".join(p[:-1] + "a" if feminino else p for p in partes)


# Número no formato brasileiro: 1.234.567,89 / 12,5 / 42.
_NUM = r"(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?"


def _numero(texto: str, feminino: bool = False) -> str:
    inteiro, _, decimal = texto.partition(",")
    inteiro = inteiro.replace(".", "")
    if not decimal and (len(inteiro) >= 9 and "." not in texto or inteiro[0] == "0" != inteiro):
        return digitos(inteiro)  # telefone, código
    fala = extenso(int(inteiro), feminino)
    if decimal:
        zeros = len(decimal) - len(decimal.lstrip("0"))
        fala += " vírgula"
        if len(decimal) > 3 or not decimal.strip("0"):
            fala += " " + digitos(decimal)
        else:
            fala += " zero" * zeros + " " + extenso(int(decimal))
    return fala


def _dinheiro(m: re.Match[str]) -> str:
    um, varios, centavo, centavos, feminino = _MOEDAS[m["moeda"]]
    valor, escala = m["valor"], m["escala"]
    sinal = "menos " if m["sinal"] else ""
    if escala:
        ligacao = "" if escala.lower() == "mil" else "de "
        return f"{sinal}{_numero(valor)} {escala.lower()} {ligacao}{varios}"
    inteiro, _, decimal = valor.partition(",")
    n = int(inteiro.replace(".", ""))
    if len(decimal) > 2:  # cotação: 5,4321
        return f"{sinal}{_numero(valor, feminino)} {varios}"
    c = int(decimal.ljust(2, "0")) if decimal else 0
    partes = []
    if n or not c:
        # "um milhão de reais", mas "um milhão e duzentos mil reais".
        redondo = n >= 1_000_000 and n % 1_000_000 == 0
        partes.append(f"{extenso(n, feminino)} {'de ' if redondo else ''}{um if n == 1 else varios}")
    if c:
        partes.append(f"{extenso(c)} {centavo if c == 1 else centavos}")
    return sinal + " e ".join(partes)


def _data(dia: str, mes: str, ano: str | None, original: str) -> str:
    d, m = int(dia), int(mes)
    if not (1 <= d <= 31 and 1 <= m <= 12):
        return original
    fala = f"{'primeiro' if d == 1 else extenso(d)} de {_MESES[m - 1]}"
    if ano:
        a = int(ano)
        fala += f" de {extenso(a + 2000 if a < 100 else a)}"
    return fala


def _hora(m: re.Match[str]) -> str:
    h, minuto = int(m["h"]), int(m["m"] or 0)
    if h > 24 or minuto > 59:
        return m.group()
    fala = extenso(h, feminino=True)
    if not minuto:
        return f"{fala} {'hora' if h in (0, 1) else 'horas'}"
    return f"{fala} e {extenso(minuto)}"


def _feminina(palavra: str) -> bool:
    """O substantivo seguinte pede "duas"? Aproximação que cobre o que aparece em respostas."""
    p = palavra.lower()
    if p in {"dias", "problemas", "programas", "sistemas", "temas", "mapas", "idiomas", "gramas",
             "quilogramas", "planetas", "dia", "programa", "problema", "sistema"}:
        return False
    return p.endswith(("as", "ções", "sões", "dades", "agens", "vezes", "a", "ção", "dade", "vez"))


def _limpar(texto: str) -> str:
    texto = re.sub(r"```.*?(?:```|\Z)|~~~.*?(?:~~~|\Z)", "\n", texto, flags=re.S)
    texto = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", texto)
    texto = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", texto)
    # Endereço some junto com o parêntese ou o "em:" que só servia para ele.
    texto = re.sub(r"[(<]?\b(?:https?|ftp|file)://[^\s>)]+[)>]?", " ", texto)
    texto = re.sub(r"\bwww\.[^\s>)]+", " ", texto)
    texto = re.sub(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\w", " ", texto)
    texto = re.sub(r"\[\d+\]", "", texto)  # marca de fonte: [1]
    # Trecho de código no meio da frase: nome simples fica, comando sai.
    texto = re.sub(r"`([^`\n]*)`", lambda m: m[1] if re.fullmatch(r"[\w .-]+", m[1]) else " ", texto)
    texto = re.sub(r"</?[a-zA-Z][^>\n]*>", " ", texto)
    linhas = []
    for linha in texto.splitlines():
        if re.fullmatch(r"[\s|:*_=-]*", linha):
            linhas.append("")
            continue
        item = re.match(r"\s*(?:[-*+•]|\d+[.)])\s+", linha)
        linha = re.sub(r"^\s*(?:#{1,6}\s+|>\s?|[-*+•]\s+|\d+[.)]\s+)+", "", linha)
        titulo = "|" not in linha and not item
        linha = re.sub(r"\s*\|\s*", ", ", linha.strip().strip("|"))
        if linha and linha[-1] not in ".!?:;,…" and (item or titulo):
            linha += "."
        linhas.append(linha)
    texto = "\n".join(linhas)
    texto = re.sub(r"(\*\*|__|~~)(.+?)\1", r"\2", texto)
    texto = re.sub(r"(?<!\w)[*_](\S(?:.*?\S)?)[*_](?!\w)", r"\1", texto)
    return re.sub(r"(?<![\w/])(?:~?/|(?=[^\W\d]))(?:[\w.~-]+/){2,}([\w.-]+)", r"\1", texto)  # caminho: só o fim


def preparar(texto: str) -> str:
    t = _limpar(unicodedata.normalize("NFC", texto))
    escala = r"(?:\s+(?P<escala>mil|milh(?:ão|ões)|bilh(?:ão|ões)|trilh(?:ão|ões))\b)?"
    t = re.sub(rf"(?P<sinal>[-−]\s?)?(?P<moeda>US\$|R\$|\$|€|£)\s?(?P<valor>{_NUM}){escala}",
               _dinheiro, t, flags=re.I)
    t = re.sub(r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m: _data(m[3], m[2], m[1], m[0]), t)
    t = re.sub(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b",
               lambda m: _data(m[1], m[2], m[3], m[0]), t)
    t = re.sub(r"\b24/7\b", "vinte e quatro horas por dia", t)
    # "3/4" sozinho pode ser fração ou nota: só é data com dois algarismos ou depois de "dia", "em"...
    t = re.sub(r"(?P<antes>\b(?:dia|em|até|de|desde|entre|para|a|e)\s+)?\b(?P<d>\d{1,2})/(?P<m>\d{1,2})\b(?!/)",
               lambda m: (m["antes"] or "") + _data(m["d"], m["m"], None, f"{m['d']}/{m['m']}")
               if m["antes"] or len(m["d"]) == len(m["m"]) == 2 else f"{m['d']} barra {m['m']}",
               t, flags=re.I)
    t = re.sub(r"\b(?P<h>\d{1,2}):(?P<m>\d{2})(?::\d{2})?(?:\s?h\b)?", _hora, t)
    t = re.sub(r"\b(?P<h>\d{1,2})\s?h(?:(?P<m>\d{2})(?:min)?)?\b", _hora, t)
    t = re.sub(r"\b(\d{1,2})([ºª°])(?!\s?C)", lambda m: ordinal(int(m[1]), m[2] == "ª"), t)
    # Endereço de rede e versão: 192.168.0.1, 0.57.1.
    t = re.sub(r"\bv?(\d+(?:\.\d+){2,})\b(?!,\d)",
               lambda m: m[0] if re.fullmatch(_NUM, m[1])
               else " ponto ".join(extenso(int(p)) for p in m[1].split(".")), t)
    # Decimal com ponto, à inglesa: 3.14 (mas 1.234 é mil duzentos e trinta e quatro).
    t = re.sub(r"\b(\d+)\.(\d{1,2}|\d{4,})\b(?![.,]\d)", r"\1,\2", t)
    t = re.sub(rf"(?<![\w-])({_NUM})\s?[-–—]\s?(?=\d)", r"\1 a ", t)
    t = re.sub(r"(?<![\w)])[-−](?=\d)", "menos ", t)
    t = re.sub(r"(?<=\d)\s?[x×]\s?(?=\d)", " por ", t)
    medidas = "|".join(sorted(map(re.escape, _MEDIDAS), key=len, reverse=True))
    t = re.sub(rf"\b({_NUM})\s?({medidas})(?![\w/²])",
               lambda m: f"{_numero(m[1])} {_MEDIDAS[m[2]][m[1] != '1']}", t)
    t = re.sub(rf"\b({_NUM})\s?%", lambda m: f"{_numero(m[1])} por cento", t)
    # Nome de peça ou modelo ("i7-9700KF") fica como está.
    t = re.sub(rf"(?<!\w)({_NUM})(?!\w)(?=(?:\s+([^\W\d_]+))?)",
               lambda m: _numero(m[1], bool(m[2]) and _feminina(m[2])), t)
    t = re.sub(r"\bn[º°]\s?", "número ", t)
    for simbolo, fala in (("&", " e "), ("=", " igual a "), ("→", ", "), ("+", " mais "),
                          (" - ", ", "), ("/", " "), ("–", ", "), ("—", ", ")):
        t = t.replace(simbolo, fala)
    t = "".join(
        " " if unicodedata.category(c) in ("So", "Sk", "Sm", "Cf", "Cs", "Co") or c in "*_#~`<>{}[]\\|^@$"
        else c
        for c in t
    )
    t = re.sub(r"\(\s*\)", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s+([.,;:!?…])", r"\1", t)
    t = re.sub(r"[,:;]+([.!?])", r"\1", t)
    return re.sub(r"\s*\n\s*", "\n", t).strip()


_ABREVIADO = re.compile(r"\b(?:sr|sra|dr|dra|prof|profa|av|etc|ex|pág|tel|obs)\.$", re.I)
_LONGA = 220


def frases(texto: str) -> list[str]:
    """Texto pronto para a voz, uma frase por item. Frase muito longa é cortada numa vírgula, para
    a fala começar logo."""
    prontas: list[str] = []
    for linha in preparar(texto).splitlines():
        atual = ""
        for parte in re.split(r"(?<=[.!?…])\s+", linha):
            atual = f"{atual} {parte}".strip()
            if not _ABREVIADO.search(atual):
                prontas.append(atual)
                atual = ""
        if atual:
            prontas.append(atual)
    saida: list[str] = []
    for frase in prontas:
        while len(frase) > _LONGA and (corte := frase.rfind(", ", 40, _LONGA)) > 0:
            saida.append(frase[:corte + 1])
            frase = frase[corte + 2:]
        if re.search(r"\w", frase):
            saida.append(frase)
    return saida
