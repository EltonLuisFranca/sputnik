"""Acha um projeto pelo nome que a pessoa falou, sem depender de onde ela guarda as coisas nem da grafia."""

from __future__ import annotations

import difflib
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

from cerebro.contratos import ErroDeFerramenta

from .programas import junto, simples

_MARCAS = {".git", "CLAUDE.md", "AGENTS.md", "package.json", "composer.json", "pyproject.toml", "requirements.txt", "Cargo.toml",
           "go.mod", "docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml", "Makefile", "CMakeLists.txt"}
_FORA = {"node_modules", "vendor", "venv", "Android", "go", "snap", "site-packages", "__pycache__"}
_FUNDO = 3          # ~/Pasta/Cliente/projeto
_ENFEITES = {"o", "a", "os", "as", "do", "da", "de", "dos", "das", "no", "na", "meu", "minha", "projeto", "pasta",
             "repositorio", "repo", "codigo", "sistema", "la"}
_VALE_S = 60


@dataclass(frozen=True)
class Projeto:
    nome: str
    pasta: Path

    @property
    def curta(self) -> str:
        return f"~/{self.pasta.relative_to(Path.home())}"

    @property
    def completo(self) -> str:
        """Com a pasta de cima, para "a API do cliente tal"."""
        cliente = len(self.pasta.relative_to(Path.home()).parts) >= _FUNDO
        return f"{self.pasta.parent.name} {self.nome}" if cliente else self.nome


_guardados: tuple[Path, float, list[Projeto]] | None = None


def projetos() -> list[Projeto]:
    global _guardados
    casa = Path.home()
    if _guardados and _guardados[0] == casa and time.monotonic() - _guardados[1] < _VALE_S:
        return _guardados[2]
    achados: list[Path] = []

    def descer(pasta: Path, fundo: int) -> int:
        """Quantos projetos há logo abaixo."""
        filhos, diretos = [], 0
        try:
            with os.scandir(pasta) as itens:
                filhos = [Path(i.path) for i in itens
                          if i.is_dir(follow_symlinks=False) and not i.name.startswith(".") and i.name not in _FORA]
        except OSError:
            return 0
        soltos = []
        for filho in filhos:
            try:
                nomes = os.listdir(filho)
                marcado = not _MARCAS.isdisjoint(nomes)
            except OSError:
                continue
            if marcado:
                achados.append(filho)
                diretos += 1
                if ".git" not in nomes and fundo < _FUNDO:      # um cliente com anotações na raiz e um repositório por parte
                    achados.extend(Path(filho, n) for n in nomes if Path(filho, n, ".git").exists())
                continue
            dentro = descer(filho, fundo + 1) if fundo < _FUNDO else 0
            if fundo > 1 and dentro:
                achados.append(filho)       # a pasta do cliente, com os projetos dele
                diretos += 1
            else:
                soltos.append(filho)
        if fundo == 2 and diretos > 1:      # pasta em que a pessoa guarda projetos: vale tudo que está nela
            achados.extend(soltos)
        return diretos

    descer(casa, 1)
    lista = [Projeto(p.name, p) for p in sorted(achados, key=lambda p: (len(p.parts), p.name.casefold()))]
    _guardados = (casa, time.monotonic(), lista)
    return lista


def _som(nome: str) -> str:
    """Grafias do mesmo som ficam iguais: a transcrição escreve nome próprio de ouvido."""
    for de, para in (("ph", "f"), (r"[cs]h", "x"), (r"[ck]|qu(?=[ei])|q", "k"), (r"th", "t"), ("h", ""), ("[zç]", "s"), ("y", "i"),
                     ("[wo]", "u"), ("e", "i"), (r"(.)\1+", r"\1")):
        nome = re.sub(de, para, nome)
    return nome


def _palavras(nome: str) -> list[str]:
    nome = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", nome)
    return [p for p in re.findall(r"[a-z0-9]+", simples(nome)) if p not in _ENFEITES]


def _parecido(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def _nota(ditas: list[str], projeto: Projeto, inteiro: str = "") -> float:
    """`inteiro` é tudo o que foi dito, colado: a transcrição pode partir um nome em palavras comuns."""
    alvo, nome = "".join(ditas), "".join(_palavras(projeto.nome)) or junto(simples(projeto.nome))
    if alvo == nome:
        return 1
    nota = 0.98 * _parecido(_som(alvo), _som(nome)) if min(len(alvo), len(nome)) > 3 else 0
    if len(inteiro) > 3 and _som(inteiro) == _som(nome):
        nota = max(nota, 0.98)
    dele = [_som(p) for p in _palavras(projeto.completo)]
    casadas = [max((_parecido(_som(d), p) for p in dele), default=0) for d in ditas]
    if min(casadas) >= 0.85 and max(map(len, ditas)) > 2:       # todas as palavras ditas estão no nome dele
        nota = max(nota, 0.8 + 0.15 * min(1, len(ditas) / len(dele)))
    return nota


def _caminho(dito: str) -> Path | None:
    if "/" in dito or dito.startswith("~"):
        try:
            pasta = (Path.home() / Path(dito).expanduser()).resolve()
        except (OSError, RuntimeError, ValueError):
            return None
        return pasta if pasta.is_dir() else None
    return None


def candidatos(dito: str) -> list[Projeto]:
    """Um só quando não há dúvida. Vários quando empatam; nenhum quando nada parece."""
    ditas = _palavras(dito.rstrip("/").rsplit("/", 1)[-1])      # o modelo inventa um caminho em volta do nome certo
    if not ditas:
        return []
    inteiro = junto(simples(dito))
    notas = sorted(((_nota(ditas, p, inteiro), p) for p in projetos()), key=lambda n: -n[0])
    notas = [n for n in notas if n[0] >= 0.78]
    if not notas:
        return []
    melhor = notas[0][0]
    return [p for n, p in notas if n >= melhor - 0.04][:5] if melhor < 1 else [p for n, p in notas if n == 1][:5]


def procurar_projeto(dito: str) -> Path | None:
    if direto := _caminho(dito.strip()):
        return direto
    achados = candidatos(dito)
    return achados[0].pasta if len(achados) == 1 else None


def achar_projeto(dito: str) -> Path:
    if pasta := procurar_projeto(dito):
        return pasta
    if varios := candidatos(dito):
        raise ErroDeFerramenta("Há mais de um projeto parecido: " + ", ".join(p.curta for p in varios)
                               + ". Pergunte à pessoa qual é.")
    nomes = ", ".join(p.nome for p in projetos()[:40]) or "nenhum"
    raise ErroDeFerramenta(f"Não achei o projeto \"{dito[:80]}\". Os que existem: {nomes}. Pergunte à pessoa qual é.")
