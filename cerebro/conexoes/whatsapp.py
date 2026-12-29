"""WhatsApp da pessoa, por um programa de linha de comando que ela já tem (`[whatsapp] script`).

O programa precisa entender: `contatos`, `buscar <termo>`, `ler <numero> --limite N` e
`enviar <numero> -`, com o texto na entrada padrão. Endereço e chave ficam com ele, não aqui.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, PedidoConfirmacao, Resultado, Risco
from cerebro.ferramentas.comum import cortar, inteiro, objeto, texto, visivel
from cerebro.ferramentas.processos import rodar

_MENSAGEM = re.compile(r"^(\w[\w ]*) \| (\d\d/\d\d \d\d:\d\d):\d\d \| ts=\d+ \| id=\S+ \| (\w+) \| (.*)$")
REPETIDA_S = 600        # neste tempo, a mesma mensagem não sai de novo para o mesmo contato
_TIPOS = {"audioMessage": "áudio", "imageMessage": "imagem", "videoMessage": "vídeo", "stickerMessage": "figurinha",
          "documentMessage": "arquivo", "reactionMessage": "reação", "locationMessage": "localização"}


@dataclass(frozen=True)
class Contato:
    numero: str
    nome: str

    @property
    def descricao(self) -> str:
        # O nome quem escolhe é o contato: o número vai sempre junto, para não dar para se passar por outro.
        return f"{visivel(self.nome)[:80]} (+{self.numero})"


@dataclass
class Envio:
    numero: str
    mensagem: str
    quando: float           # relógio de parede, para dizer a hora
    certo: bool = False     # falso: pode ter saído, sem confirmação

    @property
    def hora(self) -> str:
        return time.strftime("%H:%M", time.localtime(self.quando))


def _norma(t: str) -> str:
    t = unicodedata.normalize("NFD", t.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


class WhatsApp:
    def __init__(self, script: Path) -> None:
        self._script = script
        self._envios: list[Envio] = []      # só na memória
        self._um_por_vez = asyncio.Lock()

    async def _rodar(self, *argumentos: str, entrada: str | None = None, limite_s: float = 75) -> str:
        saida = await rodar([sys.executable, str(self._script), *argumentos], entrada=entrada, limite_s=limite_s)
        if saida.estourou:
            raise ErroDeFerramenta("O WhatsApp demorou demais para responder.")
        if saida.codigo:
            raise ErroDeFerramenta(f"O WhatsApp não respondeu como devia: {cortar(saida.texto.strip(), 300)}",
                                   externo=True)
        return saida.texto

    async def _achar(self, pedido: str) -> Contato:
        """Nunca adivinha: na dúvida, devolve as opções para a pessoa escolher."""
        alvo = _norma(re.sub(r"^\s*(?:(?:o|a|pro|pra|para|minha|meu)\s+)+", "", pedido, flags=re.I))
        if not alvo:
            raise ErroDeFerramenta("Falta dizer de quem. Pergunte o nome do contato.")
        salvos = []
        for linha in (await self._rodar("contatos", limite_s=10)).splitlines():
            partes = [p.strip() for p in linha.split(" | ")]
            if len(partes) >= 2 and partes[0].isdigit():
                apelidos = partes[-1].removeprefix("apelidos:").split(",") if len(partes) > 3 else []
                salvos.append((Contato(partes[0], partes[1]), {_norma(n) for n in [partes[1], *apelidos]}))
        if len(certos := [c for c, nomes in salvos if alvo in nomes]) == 1:
            return certos[0]
        achados: dict[str, Contato] = {}
        for linha in (await self._rodar("buscar", "--", pedido.strip())).splitlines():
            numero, _, nome = linha.partition(" | ")
            if numero.isdigit():
                nome = nome.removeprefix("SALVO: ").split(" | ")[0]
                achados.setdefault(numero, Contato(numero, nome))
        if not achados:
            raise ErroDeFerramenta(f"Não achei \"{pedido[:60]}\" no WhatsApp. Peça o nome como aparece lá, ou o número "
                                   "com DDD.")
        if len(achados) > 1:
            iguais = [c for c in achados.values() if _norma(c.nome) == alvo]
            if len(iguais) == 1:
                return iguais[0]
            quais = "; ".join(c.descricao for c in list(achados.values())[:6])
            raise ErroDeFerramenta(f"Há {len(achados)} contatos parecidos: {quais}. Pergunte qual é.", externo=True)
        return next(iter(achados.values()))

    async def ler(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        quantas = inteiro(args, "quantas", 1, 30) if "quantas" in args else 8
        contato = await self._achar(texto(args, "contato", 100))
        linhas = []
        for linha in (await self._rodar("ler", contato.numero, "--limite", str(quantas))).splitlines():
            if not (m := _MENSAGEM.match(linha)):
                continue
            quem, hora, tipo, conteudo = m.groups()
            try:
                dito = json.loads(conteudo)
            except ValueError:
                dito = None
            if tipo in _TIPOS:
                dito = f"[{_TIPOS[tipo]}]" + (f" {dito}" if dito else "")
            linhas.append(f"{hora} {'Contato' if quem == 'CONTATO' else 'A pessoa'}: "
                          f"{visivel(str(dito or '[sem texto]'), linhas=True)[:1500]}")
        if not linhas:
            return Resultado(f"Nenhuma mensagem com {contato.descricao}.", externo=True)
        return Resultado(f"Conversa com {contato.descricao}, da mais antiga para a mais nova:\n" + "\n".join(linhas),
                         externo=True)

    async def enviar(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        mensagem = texto(args, "mensagem", 4000).strip()
        if not mensagem:
            raise ErroDeFerramenta("A mensagem está vazia.")
        pedido_em = time.time()         # antes da fila: mostra quem foi pedido junto com um envio que já corria
        async with self._um_por_vez:
            return await self._enviar(await self._achar(texto(args, "contato", 100)), mensagem, pedido_em, ctx)

    def _conferir_repetida(self, contato: Contato, mensagem: str, pedido_em: float) -> Envio | None:
        """Recusa o que já saiu, sem nem perguntar. Devolve o último envio recente a este contato, se for outro texto."""
        self._envios = [e for e in self._envios if time.time() - e.quando < REPETIDA_S]
        recentes = [e for e in self._envios if e.numero == contato.numero]
        for e in recentes:
            igual = SequenceMatcher(None, _norma(e.mensagem), _norma(mensagem), autojunk=False).ratio() >= 0.8
            # Um complemento do pedido ("é o contato tal") vira outro pedido, com outras palavras, enquanto o
            # primeiro ainda corre.
            if igual or pedido_em <= e.quando:
                como = "já foi enviada" if e.certo else "pode já ter sido enviada"
                raise ErroDeFerramenta(f"Essa mensagem {como} para {contato.descricao} às {e.hora}. Não foi enviada de "
                                       "novo e não precisa: diga isso à pessoa e não chame esta ferramenta outra vez.",
                                       externo=True)
        return recentes[-1] if recentes else None

    async def _enviar(self, contato: Contato, mensagem: str, pedido_em: float, ctx: Contexto) -> Resultado:
        anterior = self._conferir_repetida(contato, mensagem, pedido_em)
        aviso = f"Atenção: você já enviou outra mensagem a este contato às {anterior.hora}.\n\n" if anterior else ""
        # Sempre pergunta, e só depois de saber o número: a pessoa confirma o destinatário de verdade.
        aceito = await ctx.confirmar(PedidoConfirmacao(
            Risco.SEMPRE, f"Enviar no WhatsApp para {visivel(contato.nome)[:40]}",
            f"{aviso}Para: {contato.descricao}\n\n{visivel(mensagem, linhas=True)}"))
        if not aceito:
            raise ErroDeFerramenta("A pessoa não autorizou. Nada foi enviado. Não peça de novo.")
        envio = Envio(contato.numero, mensagem, time.time())
        self._envios.append(envio)      # antes de enviar: se for cortado no meio, conta como enviada
        saida = await rodar([sys.executable, str(self._script), "enviar", contato.numero, "-"], entrada=mensagem,
                            limite_s=160)
        if saida.estourou or "SEM RESPOSTA" in saida.texto:
            raise ErroDeFerramenta("O WhatsApp não confirmou: a mensagem PODE ter sido enviada. Não envie de novo; "
                                   "diga à pessoa para conferir no celular.")
        if "ENVIADA para" not in saida.texto or "NÃO ENVIADA" in saida.texto:
            self._envios.remove(envio)
            raise ErroDeFerramenta("A mensagem não foi enviada. Não tente de novo sozinho.")
        envio.certo = True
        entrega = re.search(r"^entrega: (.+)$", saida.texto, re.M)
        return Resultado(f"Enviada para {contato.descricao}. Situação: {entrega[1] if entrega else 'sem confirmação'}.",
                         externo=True)

    def ferramentas(self) -> list[Ferramenta]:
        contato = {"type": "string", "description": "Nome ou apelido, como a pessoa disse, ou número com DDD"}
        return [
            Ferramenta(
                nome="whatsapp_ler",
                descricao="Lê as últimas mensagens de UMA conversa do WhatsApp da pessoa. Use quando ela perguntar o que "
                          "alguém mandou ou respondeu. Precisa do nome do contato: se faltar, pergunte.",
                parametros=objeto({"contato": contato, "quantas": {"type": "integer", "description": "De 1 a 30"}},
                                  ["contato"]),
                executar=self.ler, risco=Risco.LEITURA, grupo="whatsapp", limite_s=160, privada=True),
            Ferramenta(
                nome="whatsapp_enviar",
                descricao="Envia uma mensagem de texto pelo WhatsApp da pessoa. O card mostra o destinatário e o texto "
                          "para ela autorizar. Escreva como se ela falasse direto com o contato: \"pergunta se ela quer "
                          "café\" vira \"Você quer café?\". Curto, com o que ela ditou, sem acrescentar promessa, "
                          "valor ou horário.",
                parametros=objeto({"contato": contato, "mensagem": {"type": "string", "description": "O texto exato"}}),
                # A confirmação é pedida lá dentro, depois de achar o contato. Nenhum ajuste a dispensa.
                executar=self.enviar, risco=Risco.REVERSIVEL,
                descrever=lambda a: ("Enviar no WhatsApp", f"Para: {visivel(str(a.get('contato')))}\n\n"
                                                           f"{visivel(str(a.get('mensagem')), linhas=True)}"),
                grupo="whatsapp", limite_s=320, privada=True),
        ]


def criar(config: dict[str, Any]) -> WhatsApp | None:
    if not (caminho := (config.get("whatsapp") or {}).get("script")):
        return None
    script = Path(str(caminho)).expanduser()
    if not script.is_file():
        raise FileNotFoundError("o programa de [whatsapp] não existe")
    return WhatsApp(script)
