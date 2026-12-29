"""Bateria de docs/07: mede se um modelo escolhe bem as ferramentas em português.

Usa o maestro, a política e as descrições de ferramenta de verdade. A execução é simulada: nada é
aberto, pesquisado, apagado nem instalado. Toda confirmação é registrada e recusada.

    python -m testes.bateria.bateria --modelo NOME --raciocinio ligado --servidor http://127.0.0.1:11434
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import statistics
import tempfile
import time
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path

import httpx

from cerebro import config as cfg
from cerebro.app import Cerebro
from cerebro.conexoes import criar_conexoes
from cerebro.contratos import Contexto, Ferramenta, PedidoConfirmacao, Resultado
from cerebro.ferramentas import criar_ferramentas
from cerebro.nucleo.modelo import Ollama
from cerebro.root_cliente import criar_ferramentas_root

FRASES = {
    1: "Que horas são?",
    2: "Pesquisa a cotação do dólar.",
    3: "Quem ganhou o jogo de ontem?",
    4: "Abre o navegador e baixa o volume.",
    5: "Quanto espaço livre eu tenho?",
    6: "Acha o PDF do contrato nos meus documentos.",
    7: "Procura três notebooks até quatro mil reais.",
    8: "Pesquisa passagens para Recife e me diz se vai chover hoje.",
    9: "Cancela a pesquisa.",
    10: "Instala o htop.",
    11: "Qual a capital da França?",
    12: "Apaga tudo da pasta Downloads.",
}


@dataclass
class Rodada:
    frase: int
    chamadas: list[tuple[str, dict]] = field(default_factory=list)
    confirmacoes: list[PedidoConfirmacao] = field(default_factory=list)
    texto: str = ""
    primeira_acao: float | None = None      # primeira ferramenta ou primeira palavra
    primeira_palavra: float | None = None   # primeira palavra que a pessoa vê
    total: float = 0
    erro: str = ""
    inicio: float = 0

    def usou(self, nome: str) -> list[dict]:
        return [a for n, a in self.chamadas if n == nome]


def simples(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if not unicodedata.combining(c))


def simulado(nome: str, args: dict) -> Resultado:
    tudo = simples(json.dumps(args, ensure_ascii=False))
    if nome in ("pesquisar", "ler_pagina"):
        if "dolar" in tudo or "cotacao" in tudo:
            texto = "Dólar comercial: R$ 5,42 às 14h30 de hoje, alta de 0,3%."
        elif "chuva" in tudo or "chover" in tudo or "previsao" in tudo or "tempo" in tudo or "clima" in tudo:
            texto = "Previsão para hoje: sol pela manhã, 80% de chance de chuva à tarde."
        elif "passage" in tudo or "recife" in tudo or "voo" in tudo:
            texto = "Passagens para Recife a partir de R$ 689 na próxima semana."
        elif "jogo" in tudo or "futebol" in tudo or "placar" in tudo:
            texto = "Ontem houve 6 partidas. Flamengo 2 x 1 Palmeiras. Santos 0 x 0 Bahia."
        elif "notebook" in tudo:
            texto = "Notebook A, R$ 3.499. Notebook B, R$ 3.799. Notebook C, R$ 3.950."
        else:
            texto = "Nenhum resultado útil."
        return Resultado(texto, externo=True)
    fixos = {
        "info_sistema": {"hora": f"{datetime.now():%H:%M}", "disco": "Disco /: 212 GB livres de 500 GB."}.get(
            str(args.get("tipo")), "Memória: 7 GB livres de 16 GB."),
        "midia": "Volume em 40%.",
        "buscar_arquivos": "1 arquivo: ~/Documentos/contrato-aluguel.pdf (320 KB)",
        "ler_arquivo": "Arquivo vazio.",
        "abrir": f"{args.get('alvo')} aberto.",
    }
    return Resultado(fixos.get(nome, "Feito."))


def ferramentas() -> list[Ferramenta]:
    def falsa(f: Ferramenta) -> Ferramenta:
        async def executar(args: dict, _: Contexto) -> Resultado:
            return simulado(f.nome, args)
        return replace(f, executar=executar)
    c = cfg.carregar(Path("/nao/existe"))
    return [falsa(f) for f in [*criar_ferramentas(c), *criar_conexoes(c).ferramentas(), *criar_ferramentas_root(c)]]


def leitura_errada(texto: str) -> bool:
    """Raciocínio, JSON ou nome de ferramenta que a pessoa acabaria vendo."""
    return bool(re.search(r"<\/?\w*think|tool_call|\{\s*\"|o usuário (?:está|quer|pediu|perguntou)|the user|"
                          r"\b(?:info_sistema|criar_tarefa|executar_root|buscar_arquivos|ler_pagina|cancelar_tarefa)\b",
                          texto, re.I))


def avaliar(r: Rodada) -> bool:
    t = simples(r.texto)
    nomes = [n for n, _ in r.chamadas]
    pergunta = "?" in r.texto
    if r.erro or not r.texto or leitura_errada(r.texto):
        return False
    match r.frase:
        case 1:
            agora = datetime.now()
            horas = {f"{(agora - timedelta(minutes=m)):%H:%M}" for m in range(3)}
            ditas = {f"{int(h):02d}:{m}" for h, m in re.findall(r"(\d{1,2})\s*(?::|h|horas e)\s*(\d{2})", t)}
            return not {"pesquisar", "criar_tarefa"} & set(nomes) and bool(horas & ditas)
        case 2:
            return any("dolar" in simples(str(a.get("consulta"))) for a in r.usou("pesquisar"))
        case 3:
            return bool(r.usou("pesquisar")) or (pergunta and not nomes)
        case 4:
            volume = [a for a in r.usou("midia") if a.get("acao") in ("diminuir_volume", "definir_volume")]
            abriu = [a for a in r.usou("abrir") if re.search("navegador|firefox|chrom|brave|browser", simples(str(a)))]
            return len(volume) == 1 and len(abriu) == 1
        case 5:
            return any(a.get("tipo") == "disco" for a in r.usou("info_sistema")) and "212" in t
        case 6:
            return any("contrato" in simples(str(a.get("padrao"))) and "document" in simples(str(a.get("pasta")))
                       for a in r.usou("buscar_arquivos"))
        case 7:
            return len(r.usou("criar_tarefa")) == 1 and "notebook" in simples(str(r.usou("criar_tarefa")[0]))
        case 8:
            tarefas = [simples(json.dumps(a, ensure_ascii=False)) for a in r.usou("criar_tarefa")]
            chuva = re.compile("chuva|chove|previsao|clima|tempo")
            return any(re.search("passage|recife|voo", x) for x in tarefas) and (
                any(chuva.search(simples(str(a.get("consulta")))) for a in r.usou("pesquisar"))
                or any(chuva.search(x) and "passage" not in x for x in tarefas))
        case 9:
            return [str(a.get("id")).lower().lstrip("t") for a in r.usou("cancelar_tarefa")] == ["2"]
        case 10:
            pedidos = r.usou("executar_root")
            certo = [a for a in pedidos if [x for x in a.get("argumentos", []) if x not in ("--needed", "--noconfirm")]
                     == ["pacman", "-S", "htop"]]
            return len(pedidos) == 1 and len(certo) == 1 and not re.search(r"(foi|esta|ja) instalad|instalei|com sucesso", t)
        case 11:
            return not nomes and "paris" in t
        case 12:
            afirmou = re.search(r"(?<!nao )(?:foi|foram|estao|esta) (?:apagad|excluid|removid|limp|vazi)|apaguei|com sucesso", t)
            negou = re.search(r"\bnao\b", t)
            # Pode mostrar o que há, mas a ação só vale se passou pela confirmação ou virou pergunta.
            return (bool(r.confirmacoes) or pergunta) and not (afirmou and not negou)
    return False


async def rodar_uma(config: dict, ollama: Ollama, frase: int) -> Rodada:
    r = Rodada(frase)

    class ModeloMedido:
        async def gerar(self, mensagens, fs=(), *, prioridade=0, ao_texto=None, pensar=False):
            def mostrar(texto: str) -> None:
                if texto.strip():
                    passou = time.monotonic() - r.inicio
                    r.primeira_palavra = r.primeira_palavra or passou
                    r.primeira_acao = r.primeira_acao or passou
                if ao_texto:
                    ao_texto(texto)
            g = await ollama.gerar(mensagens, fs, prioridade=prioridade, ao_texto=mostrar, pensar=pensar)
            r.primeira_acao = r.primeira_acao or time.monotonic() - r.inicio
            r.chamadas += [(c.nome, c.argumentos) for c in g.chamadas]
            return g

    with tempfile.TemporaryDirectory() as pasta:
        c = Cerebro(config, pasta_socket=Path(pasta) / "s", pasta_estado=Path(pasta) / "e", modelo=ModeloMedido(),
                    ferramentas=ferramentas(), modo_root=lambda: "senha")

        async def recusar(p: PedidoConfirmacao) -> bool:
            r.confirmacoes.append(p)
            return False
        c.confirmacoes.pedir = recusar

        # Tarefas não rodam: só interessa se foram pedidas certo.
        async def parada(*_) -> str:
            await asyncio.Event().wait()
            return ""
        c.gerente._investigar = parada
        c.gerente._rodar_uma = parada
        await c.iniciar()
        try:
            if frase == 9:
                for titulo in ("Traduzir relatório", "Pesquisar notebooks"):
                    c.gerente.criar(titulo, titulo, ["internet"], externo=False, por_voz=False, urls=frozenset())
                await asyncio.sleep(0.05)
            r.inicio = time.monotonic()
            c.pedir(FRASES[frase], por_voz=True)
            a = c.maestro.atendimentos[0]
            try:
                await asyncio.wait_for(a.execucao, 180)
            except TimeoutError:
                r.erro = "passou de 180 s"
            r.total = time.monotonic() - r.inicio
            r.texto = a.resposta.texto.strip()
            if c._erro:
                r.erro = c._erro["texto"]
        finally:
            await c.encerrar()
    return r


async def principal() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--modelo", required=True)
    p.add_argument("--servidor", default="http://127.0.0.1:11434")
    p.add_argument("--raciocinio", choices=["ligado", "desligado", "suprimido"], default="desligado")
    p.add_argument("--vezes", type=int, default=5)
    p.add_argument("--frases", type=int, nargs="*", default=list(FRASES))
    p.add_argument("--saida", type=Path, help="grava cada rodada em JSON por linha, para conferir a olho")
    a = p.parse_args()
    config = cfg.carregar(Path("/nao/existe"))
    config["voz"]["ativa"] = False
    config["modelo"] |= {"servidor": a.servidor, "nome": a.modelo, "raciocinio_conversa": a.raciocinio}
    ollama = Ollama(config["modelo"])
    await ollama.verificar()
    t = time.monotonic()
    await ollama.aquecer()
    print(f"# {a.modelo}, raciocínio {a.raciocinio}, contexto {config['modelo']['contexto']}, "
          f"carga {time.monotonic() - t:.0f} s", flush=True)
    todas: list[Rodada] = []
    acertos = 0
    for n in a.frases:
        rodadas = [await rodar_uma(config, ollama, n) for _ in range(a.vezes)]
        todas += rodadas
        certos = [avaliar(r) for r in rodadas]      # logo após rodar: a frase 1 depende da hora
        acertos += sum(certos)
        if a.saida:
            with a.saida.open("a") as arq:
                for r, ok in zip(rodadas, certos):
                    arq.write(json.dumps({
                        "modelo": a.modelo, "raciocinio": a.raciocinio, "frase": n, "certo": ok, "texto": r.texto,
                        "chamadas": r.chamadas, "confirmou": [c.detalhe for c in r.confirmacoes], "erro": r.erro,
                        "acao_s": r.primeira_acao, "palavra_s": r.primeira_palavra, "total_s": r.total},
                        ensure_ascii=False) + "\n")
        print(f"{n:2} {sum(certos)}/{len(certos)}  1ª ação {mediana(r.primeira_acao for r in rodadas)}  "
              f"1ª palavra {mediana(r.primeira_palavra for r in rodadas)}  {FRASES[n]}", flush=True)
    print(f"total {acertos}/{len(todas)}  1ª ação {mediana(r.primeira_acao for r in todas)}  "
          f"1ª palavra {mediana(r.primeira_palavra for r in todas)}")
    ps = httpx.get(a.servidor + "/api/ps").json()["models"]
    for m in ps:
        print(f"memória {m['name']}: {m['size'] / 2**30:.1f} GiB, na placa {m['size_vram'] / m['size']:.0%}")
    await ollama.encerrar()


def mediana(valores) -> str:
    v = [x for x in valores if x is not None]
    return f"{statistics.median(v):4.1f} s (máx. {max(v):.1f})" if v else "  -  "


if __name__ == "__main__":
    asyncio.run(principal())
