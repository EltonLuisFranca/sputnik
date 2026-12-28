"""Janelas abertas: fechar, trazer para a frente e listar. Fala com o Hyprland pelo `hyprctl`."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, PedidoConfirmacao, Resultado, Risco

from .comum import objeto, opcao, texto, visivel
from .processos import rodar
from .programas import Programa, junto, nome_do_programa, procurar_programa, programa_do_apelido, simples

_ATUAL = {"", "janela", "atual", "janela atual", "esta", "essa", "isso", "esta janela", "essa janela"}
_PASTA = re.compile(r"^(?:a |as |o |os )?(?:pasta|pastas|diretorio)\b(?: (?:de|da|do|dos|das))? ?")
_ARTIGO = re.compile(r"^(?:a |o |as |os )?(?:janela |site |pagina |aba )?(?:de |da |do )?")


@dataclass(frozen=True)
class Janela:
    endereco: str
    classe: str
    titulo: str
    ordem: int          # 0 é a que está em uso


async def abertas() -> list[Janela] | None:
    """Da mais recente para a mais antiga. None: não deu para saber."""
    saida = await rodar(["hyprctl", "clients", "-j"], limite_s=3)
    try:
        janelas = [Janela(j["address"], j.get("initialClass") or j.get("class", ""), j.get("title", ""),
                          j.get("focusHistoryID", 99)) for j in json.loads(saida.texto) if j.get("mapped", True)]
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
    # O endereço vai dentro de um comando: só passa o que é mesmo um endereço.
    return sorted((j for j in janelas if re.fullmatch(r"0x[0-9a-f]+", j.endereco)), key=lambda j: j.ordem)


async def _mandar(ordem: str, janela: Janela) -> None:
    saida = await rodar(["hyprctl", "dispatch", f'{ordem}({{window = "address:{janela.endereco}"}})'], limite_s=3)
    if saida.codigo or saida.texto.strip() != "ok":
        raise ErroDeFerramenta("O gerenciador de janelas recusou o comando. Nada mudou.")


async def focar(janela: Janela) -> None:
    await _mandar("hl.dsp.focus", janela)


def do_programa(janelas: list[Janela], programa: Programa) -> list[Janela]:
    nomes = {junto(n) for n in programa.nomes}
    return [j for j in janelas if junto(simples(j.classe)) in nomes]


async def achar(janelas: list[Janela], alvo: str) -> tuple[list[Janela], bool]:
    """As janelas e se foi pelo título, que é menos certo que pelo programa."""
    nome = simples(alvo)
    if nome in _ATUAL:
        return janelas[:1], False
    gerenciador = await programa_do_apelido("arquivos")
    pastas = do_programa(janelas, gerenciador) if gerenciador else []
    caminho = alvo.startswith(("/", "~"))
    if caminho or _PASTA.match(nome):
        nome = simples(PurePath(alvo).name) if caminho else _PASTA.sub("", nome)
        certas = [j for j in pastas if junto(nome) and junto(nome) in junto(simples(j.titulo))]
        return certas or pastas[:1], False
    programa = await programa_do_apelido(nome) or procurar_programa(alvo)[0]
    if programa and (certas := do_programa(janelas, programa)):
        return certas, False
    nome = junto(_ARTIGO.sub("", nome))
    if len(nome) < 3:
        return [], False
    if certas := [j for j in janelas if nome in junto(simples(j.classe))]:
        return certas, False
    certas = [j for j in janelas if nome in junto(simples(j.titulo))]
    return certas, any(j not in pastas for j in certas)


def _listar(janelas: list[Janela]) -> Resultado:
    """Já vem contado por programa: o modelo erra a conta, e confunde números do título com janelas."""
    if not janelas:
        return Resultado("Nenhum programa com janela aberta.")
    grupos: dict[str, list[str]] = {}
    for j in janelas:
        nome = nome_do_programa(j.classe)
        # "(2972) Vídeo — Zen Browser": o número são avisos do site, e o fim repete o programa.
        titulo = re.sub(r"^\(\d+\+?\)\s*", "", j.titulo)
        titulo = re.sub(rf"\s+[—-]\s+{re.escape(nome)}$", "", titulo)
        grupos.setdefault(nome, []).append(visivel(titulo)[:70])
    linhas = [f"{len(grupos)} programas abertos, {len(janelas)} janelas no total."]
    linhas += [f"- {nome}: {len(t)} {'janela' if len(t) == 1 else 'janelas'}. Mostrando: {'; '.join(t)}"
               for nome, t in grupos.items()]
    return Resultado("\n".join(linhas), externo=True)       # um título pode ter sido escrito por uma página


async def _janela(args: dict[str, Any], ctx: Contexto) -> Resultado:
    acao = opcao(args, "acao", ("fechar", "focar", "listar"))
    alvo = texto(args, "alvo", 300, padrao="").strip()
    janelas = await abertas()
    if janelas is None:
        raise ErroDeFerramenta("Não consegui ver as janelas abertas.")
    if acao == "listar":
        return _listar(janelas)
    certas, pelo_titulo = await achar(janelas, alvo)
    if not certas:
        programas = ", ".join(sorted({visivel(j.classe) for j in janelas})) or "nenhum"
        raise ErroDeFerramenta(f"Nenhuma janela aberta de \"{alvo[:80]}\". Programas com janela: {programas}.")
    if acao == "focar":
        await focar(certas[0])
        return Resultado(f"{certas[0].classe} está na frente.")
    if len(certas) > 1 or pelo_titulo:
        quantas = "esta janela" if len(certas) == 1 else f"estas {len(certas)} janelas"
        aceito = await ctx.confirmar(PedidoConfirmacao(
            Risco.MUDA, f"Fechar {quantas}, com todas as abas",
            "\n".join(f"{visivel(j.classe)}: {visivel(j.titulo)}" for j in certas)))
        if not aceito:
            raise ErroDeFerramenta("A pessoa não autorizou. Nada foi fechado.")
    for j in certas:
        await _mandar("hl.dsp.window.close", j)
    restam = {j.endereco for j in certas}
    for _ in range(15):
        await asyncio.sleep(0.15)
        if (agora := await abertas()) is not None and not (restam := restam & {j.endereco for j in agora}):
            quais = certas[0].classe if len(certas) == 1 else f"{len(certas)} janelas"
            return Resultado(f"Fechado: {quais}.")
    raise ErroDeFerramenta("Pedi para fechar, mas a janela continua aberta. Ela pode estar perguntando se é para salvar.")


def _descrever(args: dict[str, Any]) -> tuple[str, str]:
    alvo = visivel(str(args.get("alvo") or "a janela em uso"))
    return ("Fechar uma janela" if args.get("acao") == "fechar" else "Mexer nas janelas"), f"{args.get('acao')}: {alvo}"


def criar(config: dict[str, Any]) -> list[Ferramenta]:
    return [Ferramenta(
        nome="janela",
        descricao="Fecha, traz para a frente ou lista janelas abertas. Use quando a pessoa disser \"fecha...\", "
                  "\"vai para...\" ou perguntar o que está aberto.",
        parametros=objeto({
            "acao": {"type": "string", "enum": ["fechar", "focar", "listar"]},
            "alvo": {"type": "string", "description": "Nome do programa ou, para pasta, \"pasta Downloads\". "
                                                      "Vazio: a janela em uso"},
        }, ["acao"]),
        executar=_janela,
        risco=lambda args: Risco.LEITURA if args.get("acao") == "listar" else Risco.REVERSIVEL,
        descrever=_descrever, grupo="acoes", limite_s=15,
    )]
