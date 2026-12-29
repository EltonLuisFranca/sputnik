"""Memória do que a pessoa copiou: só textos, só na memória do programa, por um dia.

Nada vai para o disco, porque senha também se copia. O que parece segredo nem entra."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco

from . import teclado
from .comum import inteiro, objeto, opcao, texto, visivel
from .programas import simples

log = logging.getLogger("sputnik.copiados")
QUANTOS, DURA_S, MAIOR = 200, 24 * 3600, 100_000
_ENDERECO = re.compile(r"https?://\S+", re.I)
_CHAVE = re.compile(r"-----BEGIN|\b(?:sk|pk|rk|ghp|gho|xox[bp]|glpat)[-_]\w{8,}|\bAKIA\w{12,}|\beyJ[\w-]{10,}\.")
_VAZIAS = {"o", "a", "os", "as", "um", "uma", "de", "do", "da", "que", "eu", "copiei", "aquele", "aquela", "hoje", "cedo",
           "ontem", "texto", "coisa", "link", "endereco", "site"}


def parece_segredo(t: str) -> bool:
    t = t.strip()
    if _CHAVE.search(t):
        return True
    digitos = re.sub(r"[ .-]", "", t)
    if re.fullmatch(r"\d{13,19}", digitos):     # cartão: confere o dígito
        soma = sum(sum(divmod(int(d) * 2, 10)) if i % 2 else int(d) for i, d in enumerate(reversed(digitos)))
        return soma % 10 == 0
    if re.search(r"\s", t) or _ENDERECO.match(t) or not 8 <= len(t) <= 200 or re.fullmatch(r"[~./]?[\w./@+-]*\.\w{1,6}", t):
        return False
    classes = sum(bool(re.search(p, t)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^\w]"))
    return classes >= 3 and bool(re.search(r"\d", t))


@dataclass(frozen=True)
class Copia:
    quando: float
    texto: str


class Copiados:
    def __init__(self) -> None:
        self._itens: deque[Copia] = deque(maxlen=QUANTOS)
        self._vigia: asyncio.Task | None = None
        self.pausado = False            # o próprio assistente está copiando

    async def iniciar(self) -> None:
        self._vigia = asyncio.create_task(self._vigiar())

    async def encerrar(self) -> None:
        if self._vigia:
            self._vigia.cancel()
            await asyncio.gather(self._vigia, return_exceptions=True)

    async def _vigiar(self) -> None:
        while True:
            processo = None
            try:
                # Só avisa que mudou. O conteúdo é lido depois de conferir se não é senha.
                processo = await asyncio.create_subprocess_exec(
                    "wl-paste", "--watch", "echo", "mudou", stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
                while await processo.stdout.readline():
                    if not self.pausado:
                        await self._anotar()
            except OSError:
                log.warning("sem wl-paste: não dá para lembrar o que foi copiado")
                return
            finally:
                if processo and processo.returncode is None:
                    processo.terminate()
            await asyncio.sleep(5)

    async def _anotar(self) -> None:
        tipos = await teclado.tipos_copiados()
        # Gerenciadores de senha marcam o que copiam.
        if any("password" in t.lower() for t in tipos) or not any(t.startswith("text") or t == "STRING" for t in tipos):
            return
        if t := await teclado.ler_copiado():
            self.guardar(t)

    def guardar(self, t: str, quando: float | None = None) -> None:
        if not t.strip() or len(t) > MAIOR or parece_segredo(t):
            return
        for igual in [c for c in self._itens if c.texto == t]:
            self._itens.remove(igual)
        self._itens.append(Copia(quando or time.time(), t))

    def recentes(self) -> list[Copia]:
        return [c for c in reversed(self._itens) if time.time() - c.quando < DURA_S]

    def ultimo_endereco(self) -> str | None:
        return next((m.group() for c in self.recentes() if (m := _ENDERECO.search(c.texto))), None)

    def procurar(self, busca: str) -> list[Copia]:
        palavras = [p for p in re.findall(r"\w+", simples(busca)) if p not in _VAZIAS]
        so_links = bool(re.search(r"\b(?:link|endereco|site|url)\b", simples(busca)))
        achados = []
        for c in self.recentes():
            if so_links and not _ENDERECO.search(c.texto):
                continue
            corpo = simples(c.texto)
            nota = sum(p in corpo for p in palavras)
            if nota or not palavras:
                achados.append((nota, c))
        achados.sort(key=lambda a: -a[0])       # empate: fica o mais recente
        return [c for _, c in achados]

    async def _usar(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        acao = opcao(args, "acao", ("listar", "copiar", "colar"))
        achados = self.procurar(texto(args, "busca", 200, padrao=""))
        if not achados:
            raise ErroDeFerramenta("Nada parecido entre o que foi copiado. A memória vai até um dia e recomeça quando o "
                                   "assistente reinicia.")
        if acao == "listar":
            linhas = [f"{i}. {time.strftime('%H:%M', time.localtime(c.quando))}: {visivel(c.texto.strip())[:100]}"
                      for i, c in enumerate(achados[:10], 1)]
            return Resultado("Copiados, do mais recente para o mais antigo:\n" + "\n".join(linhas), externo=True)
        n = inteiro(args, "numero", 1, len(achados)) if args.get("numero") else 1
        escolhido = achados[n - 1]
        trecho = visivel(escolhido.texto.strip())[:80]
        if acao == "colar":
            await teclado.colar(escolhido.texto)
            return Resultado(f"Colado onde estava o cursor: {trecho}", externo=True)
        await teclado.copiar(escolhido.texto)
        return Resultado(f"Copiado de novo, é só colar: {trecho}", externo=True)

    def ferramentas(self) -> list[Ferramenta]:
        return [Ferramenta(
            nome="copiados",
            descricao="Lembra textos e links que a pessoa copiou hoje. Use quando ela disser \"cola aquele link que "
                      "copiei\" ou \"o que eu copiei hoje?\". colar escreve onde está o cursor; copiar deixa pronto "
                      "para ela colar.",
            parametros=objeto({
                "acao": {"type": "string", "enum": ["listar", "copiar", "colar"]},
                "busca": {"type": "string", "description": "Palavras do que foi copiado, ou \"link\". Vazio: o último"},
                "numero": {"type": "integer", "description": "Posição na lista, se já listou com a mesma busca"},
            }, ["acao"]),
            executar=self._usar, risco=Risco.REVERSIVEL,
            descrever=lambda a: ("Usar algo que você copiou", f"{a.get('acao')}: {visivel(str(a.get('busca') or 'o último'))}"),
            grupo="acoes", limite_s=20, privada=True)]
