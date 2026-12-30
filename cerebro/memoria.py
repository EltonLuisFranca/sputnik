"""Memória em arquivos de texto, numa pasta que a pessoa pode abrir, corrigir e apagar.

- `sobre-voce.md`: o que ela contou de si. Vai em todo pedido, até `SEMPRE` caracteres.
- `aprendi.md`: comandos que falharam e a correção que funcionou. Só entra o que combina com o pedido.
- Qualquer outro `.md` que ela puser na pasta é consultado como o `aprendi.md`.

Cada linha é uma lembrança. As que começam com # ou > são só para quem lê o arquivo.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Sequence
from datetime import date
from pathlib import Path

from cerebro.contratos import ErroDeFerramenta, PedidoConfirmacao, Risco
from cerebro.ferramentas.comum import visivel
from cerebro.ferramentas.copiados import parece_segredo
from cerebro.ferramentas.investigar import sem_segredos
from cerebro.ferramentas.programas import simples
from cerebro.nucleo.contexto import Msg
from cerebro.nucleo.politica import RECUSADO
from cerebro.nucleo.tarefas import gravar_privado

log = logging.getLogger("sputnik.memoria")
MAIOR_FATO = 200        # caracteres: uma fala maior que isso é pedido, não fato
SEMPRE = 1500           # caracteres sobre a pessoa em todo pedido
COMBINAM = 900          # caracteres do que combina com o pedido
QUANTAS = 3
MAIOR = 256 * 1024      # arquivo maior que isso não é lido
APRENDIDAS = 200        # linhas em aprendi.md: as mais antigas saem
# Só aprende num pedido que usou apenas estas: nada do que veio de site, mensagem ou arquivo alheio entra na memória.
_LOCAIS = {"executar", "investigar", "buscar_arquivos", "info_sistema"}
_SENHA = re.compile(r"\b(?:senha|password|passwd|pin|token|codigo de seguranca|cvv|secret|api.?key)\b")
_VAZIAS = {"que", "para", "pra", "com", "sem", "por", "favor", "uma", "uns", "dos", "das", "nos", "nas", "meu", "minha", "meus",
           "minhas", "esse", "essa", "este", "esta", "isso", "ele", "ela", "voce", "sputnik", "faz", "fazer", "pasta", "arquivo",
           "sobre", "qual", "quais", "quem", "falhou", "deu", "certo", "home", "usr", "bin", "nao", "mais", "tem", "foi", "sao"}
# Frases que guardam ou apagam, reconhecidas aqui e não pelo modelo: com uma ferramenta para isso, o de 8B quis guardar
# "cansado", consultava a memória em pergunta comum e, ao ouvir "esquece", mandava guardar.
_ANTES = r"^(?:(?:oi|ei|sputnik|por favor|entao|olha|e|ai)[ ,.!]+)*"
_GUARDA = re.compile(_ANTES + r"(?:(?:se )?lembr[ae](?:-se)?(?: ai)?(?: sempre)?(?: de)? que |guard[ae] (?:ai |isso )?(?:na (?:sua )?memoria|que )|"
                     r"(?:pode |voce pode )?me cham[ae]r? (?:so )?de |meu (?:nome|apelido) e |quando eu (?:falar|disser|pedir) .+(?:,| e | quero | significa )|"
                     r"(?:a partir de agora|(?:daqui|de agora) (?:para|pra|em) (?:a )?(?:frente|diante))\b|(?:eu )?(?:nao )?gosto (?:que|quando) (?:voce|vc)\b|"
                     r"(?:sempre|nunca) \w+)")
_APAGA = re.compile(_ANTES + r"(?:esquec[ae] (?:de )?(?:que |o que eu (?:disse|falei|contei) (?:sobre |de |que )?)|"
                    r"(?:apag|tir|remov)[ae] (?:isso )?da (?:sua )?memoria )")
# O pedido de guardar sai; o fato fica como ela disse.
_COMECO = re.compile(r"^(?:(?:oi|ei|sputnik|por favor|ent[aã]o|olha|e|a[ií])[ ,.!]+)*(?:(?:(?:se )?lembr[ae](?:-se)?(?: a[ií])?(?: sempre)?(?: de)? que"
                     r"|guard[ae] (?:a[ií] |isso )?(?:na (?:sua )?mem[oó]ria(?: que)?|que))[ :,]+)?", re.I)
_PERGUNTA = re.compile(r"\b(?:o que|oque|que|tudo (?:o )?que)\b.{0,12}\b(?:voce|vc|ce)\b.{0,8}\b(?:sabe|lembra|guardou|conhece|aprendeu|tem)\b"
                       r"(?:.{0,10}\b(?:sobre|de|na sua|na) (?:mim|memoria)| ate agora| comigo)\W*$")
_ERRADO = re.compile(r"\. Falhou: .*?\. Deu certo: ")
_SOBRE = """# Sobre você
> O Sputnik lê estas linhas em todo pedido. Uma por linha; pode corrigir e apagar à vontade.
> Só as primeiras cabem sempre (uns 1500 caracteres). As outras ele procura quando combinam com o pedido.
"""
_APRENDI = """# O que o Sputnik aprendeu
> Comandos que falharam e a correção que funcionou, guardados sozinhos. Pode corrigir e apagar à vontade.
"""


def _radicais(t: str) -> set[str]:
    """Começo das palavras: "compacta" e "compactar" combinam."""
    return {p[:5] for p in re.findall(r"[^\W_]{3,}", simples(t)) if p not in _VAZIAS}


def tem_segredo(t: str) -> bool:
    return bool(_SENHA.search(simples(t))) or sem_segredos(t) != t or any(map(parece_segredo, re.split(r"[\s\"'=,\[\]]+", t)))


def perguntou(pedido: str) -> bool:
    """"O que você sabe sobre mim?": a resposta sai dos arquivos, sem o modelo."""
    return len(pedido) < 100 and bool(_PERGUNTA.search(simples(pedido)))


def pediu(pedido: str) -> str:
    """"guardar", "apagar" ou nada."""
    p = " ".join(simples(pedido).split())
    if "?" in p or len(p) > MAIOR_FATO:
        return ""
    return "apagar" if _APAGA.search(p) else "guardar" if _GUARDA.search(p) else ""


def correcao(msgs: Sequence[Msg]) -> tuple[str, list[str]] | None:
    """O primeiro comando que falhou e os que funcionaram depois dele, se o pedido terminou bem."""
    fila = [c for m in msgs for c in m.chamadas]
    if any(c.nome not in _LOCAIS for c in fila):
        return None
    falhou, certos, bem = "", [], False
    for chamada, m in zip(fila, (m for m in msgs if m.papel == "tool")):
        if chamada.nome != "executar":
            continue
        if RECUSADO.texto in m.texto:
            return None
        comando = json.dumps(chamada.argumentos.get("argumentos"), ensure_ascii=False)
        if onde := chamada.argumentos.get("pasta"):
            comando += f" em {onde}"
        bem = not m.texto.startswith("ERRO: ")
        if not bem:
            falhou = falhou or comando
        elif falhou and comando not in certos:
            certos.append(comando)
    return (falhou, certos) if bem and certos and len(certos) <= 3 else None


class Memoria:
    def __init__(self, pasta: Path) -> None:
        self.pasta = pasta
        self._sobre, self._aprendi = pasta / "sobre-voce.md", pasta / "aprendi.md"

    def iniciar(self) -> None:
        try:
            for arquivo, comeco in ((self._sobre, _SOBRE), (self._aprendi, _APRENDI)):
                if not arquivo.exists():
                    gravar_privado(arquivo, comeco)
        except OSError as e:
            log.error("não deu para criar a pasta de memória: %s", type(e).__name__)

    # ── ler: a cada pedido, porque a pessoa pode ter mexido no arquivo ──

    @staticmethod
    def _texto(arquivo: Path) -> str:
        try:
            return arquivo.read_text("utf-8", "replace") if arquivo.stat().st_size <= MAIOR else ""
        except OSError:
            return ""

    def _linhas(self, arquivo: Path) -> list[str]:
        return [li.strip() for li in self._texto(arquivo).splitlines() if li.strip() and li.lstrip()[0] not in "#>"]

    def _separar(self) -> tuple[list[str], list[str]]:
        """(o que vai sempre, o que não coube)."""
        linhas, usado = self._linhas(self._sobre), 0
        for i, li in enumerate(linhas):
            usado += len(li) + 1
            if usado > SEMPRE:
                return linhas[:i], linhas[i:]
        return linhas, []

    def sobre(self) -> str:
        linhas = self._separar()[0]
        return "\nO que a pessoa já contou de si, nas palavras dela. Respeite sempre, sem comentar:\n" + "\n".join(linhas) if linhas else ""

    def _outros(self) -> list[Path]:
        return sorted(a for a in self.pasta.glob("*.md") if a != self._sobre)

    def combina(self, pedido: str) -> str:
        """As lembranças que têm a ver com o pedido, para ele não depender de o modelo lembrar de procurar."""
        querem = _radicais(pedido)
        if not querem:
            return ""
        linhas = [*self._separar()[1], *(li for a in self._outros() for li in self._linhas(a))]
        minimo = min(2, len(querem))
        notas = sorted(((len(querem & _radicais(li)), i) for i, li in enumerate(linhas)), reverse=True)
        escolhidas, usado = [], 0
        for nota, i in notas[:QUANTAS]:
            usado += len(linhas[i])
            if nota < minimo or usado > COMBINAM:
                break
            # Com o comando errado à vista, o modelo o copiava outra vez.
            escolhidas.append(_ERRADO.sub(". Já funcionou, use direto este comando: ", linhas[i]))
        return "\nDa sua memória, sobre este pedido:\n" + "\n".join(escolhidas) if escolhidas else ""

    # ── guardar ──

    def _acrescentar(self, arquivo: Path, linha: str, maximo: int = 0, no_lugar_de: str = "") -> None:
        """`no_lugar_de`: a correção nova de um mesmo pedido substitui a antiga."""
        tudo = [*(li for li in self._texto(arquivo).splitlines() if not no_lugar_de or no_lugar_de not in li), linha]
        lembrancas = [i for i, li in enumerate(tudo) if li.startswith("- ")]
        velhas = set(lembrancas[:-maximo]) if maximo else set()
        gravar_privado(arquivo, "\n".join(li for i, li in enumerate(tudo) if i not in velhas) + "\n")

    def aprender(self, pedido: str, msgs: Sequence[Msg]) -> None:
        """Depois de um pedido em que um comando falhou e a correção funcionou."""
        if not (achada := correcao(msgs)):
            return
        falhou, certos = achada
        certo = " e depois ".join(certos)
        dito = visivel(f"\"{' '.join(pedido.split())[:160]}\"")
        linha = visivel(f"- {date.today():%d/%m/%Y}: {dito}. Falhou: {falhou}. Deu certo: {certo}")
        if len(linha) > COMBINAM or tem_segredo(linha) or any(f"Deu certo: {visivel(certo)}" in li for li in self._linhas(self._aprendi)):
            return
        try:
            self._acrescentar(self._aprendi, linha, APRENDIDAS, no_lugar_de=f": {dito}. Falhou: ")
        except OSError as e:
            log.error("não deu para guardar o que aprendi: %s", type(e).__name__)

    def contar(self) -> tuple[str, str]:
        """(o que falar, tudo o que há, para o card)."""
        dela = [li.removeprefix("- ").rstrip(".") for li in self._linhas(self._sobre)]
        outras = [li.removeprefix("- ") for a in self._outros() for li in self._linhas(a)]
        dito = "O que você já me contou: " + ". ".join(dela[:4]) + "." if dela else "Você ainda não me contou nada para guardar."
        if outras:
            dito += f" E aprendi {len(outras)} coisa{'s' * (len(outras) > 1)} trabalhando."
        if len(dela) > 4 or outras:
            dito += " A lista está no card."
        return dito, "\n".join(f"• {li}" for li in [*dela, *outras])

    # ── o que a pessoa manda guardar ou apagar ──

    def preparar(self, pedido: str) -> tuple[PedidoConfirmacao, Callable[[], str]]:
        """O que mostrar para ela autorizar e o que fazer depois do sim. O texto mostrado é o que vai para o arquivo."""
        if pediu(pedido) == "apagar":
            arquivo, linha = self._qual(_APAGA.sub("", " ".join(simples(pedido).split())))
            return PedidoConfirmacao(Risco.SEMPRE, "Apagar da memória", visivel(linha.removeprefix("- "))), lambda: self._apagar(arquivo, linha)
        dito = _COMECO.sub("", " ".join(pedido.split()))
        fato = visivel(dito[:1].upper() + dito[1:])
        if not fato:
            raise ErroDeFerramenta("Faltou dizer o que é para lembrar.")
        if tem_segredo(dito):
            raise ErroDeFerramenta("Senhas e códigos não vão para a memória. Não guardei.")
        if any(simples(fato) == simples(li.removeprefix("- ")) for li in self._linhas(self._sobre)):
            raise ErroDeFerramenta("Isso eu já sei.")
        return PedidoConfirmacao(Risco.SEMPRE, "Guardar na memória", fato), lambda: self._guardar(fato)

    def _guardar(self, fato: str) -> str:
        self._acrescentar(self._sobre, f"- {fato}")
        return "Guardado. Vou lembrar disso."

    def _apagar(self, arquivo: Path, linha: str) -> str:
        linhas = self._texto(arquivo).splitlines()
        if (i := next((i for i, li in enumerate(linhas) if li.strip() == linha), None)) is not None:
            gravar_privado(arquivo, "\n".join(linhas[:i] + linhas[i + 1:]) + "\n")
        return "Pronto, esqueci."

    def _qual(self, assunto: str) -> tuple[Path, str]:
        querem = _radicais(assunto)
        notas = [(len(querem & _radicais(li)), a, li) for a in (self._sobre, *self._outros()) for li in self._linhas(a)]
        melhor = max((n for n, *_ in notas), default=0)
        achadas = [(a, li) for n, a, li in notas if n == melhor]
        if not melhor:
            raise ErroDeFerramenta("Não achei isso na minha memória.")
        if len(achadas) > 1:
            raise ErroDeFerramenta("Mais de uma lembrança combina com isso. Diga com mais detalhes qual é.")
        return achadas[0]
