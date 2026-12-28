"""Buscar, ler e escrever arquivos."""

from __future__ import annotations

import asyncio
import fnmatch
import os
import stat
import tempfile
import threading
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from cerebro.contratos import (
    Contexto, ErroDeFerramenta, Ferramenta, PedidoConfirmacao, Resultado, Risco,
)

from .caminhos import casa, e_segredo, e_sensivel, resolver
from .comum import cortar, objeto, tamanho, texto, visivel

LIMITE_LEITURA = 2 * 1024 * 1024
LIMITE_COPIA = 50 * 1024 * 1024
LIMITE_BUSCA_S = 20.0
_PULAR = {"node_modules", "__pycache__", "site-packages", "vendor", "lost+found"}
_SISTEMA = ("/proc", "/sys", "/dev", "/run")
_MASCARA = os.umask(0o077)     # só dá para ler trocando. Aqui, antes de haver outras linhas de execução
os.umask(_MASCARA)


def _simples(nome: str) -> str:
    """Sem acento e sem maiúscula, para achar "contrato" em "Contrato" e "orcamento" em "Orçamento"."""
    sem = unicodedata.normalize("NFKD", nome)
    return "".join(c for c in sem if not unicodedata.combining(c)).casefold()


def _varrer(pasta: Path, padrao: str, parar: threading.Event) -> tuple[list[tuple[float, int, str]], int, bool]:
    """Achados (data, tamanho, caminho), quantos segredos foram omitidos e se a busca foi completa."""
    molde = _simples(padrao)
    curinga = any(c in molde for c in "*?[")
    palavras = molde.split()
    achados: list[tuple[float, int, str]] = []
    omitidos = 0
    fila = [str(pasta)]
    while fila:
        if parar.is_set() or len(achados) >= 5000:
            return achados, omitidos, False
        try:
            itens = list(os.scandir(fila.pop()))
        except OSError:
            continue
        for item in itens:
            if item.name.startswith(".") and not molde.startswith("."):
                continue
            nome = _simples(item.name)
            try:
                e_pasta = item.is_dir(follow_symlinks=False)
                bate = fnmatch.fnmatchcase(nome, molde) if curinga else all(p in nome for p in palavras)
                if (bate or e_pasta) and e_segredo(Path(item.path)):
                    omitidos += bate
                    continue
                if bate:
                    dados = item.stat(follow_symlinks=False)
                    achados.append((dados.st_mtime, -1 if e_pasta else dados.st_size, item.path))
                if e_pasta and item.name not in _PULAR and item.path not in _SISTEMA:
                    fila.append(item.path)
            except OSError:
                continue
    return achados, omitidos, True


async def _buscar(args: dict[str, Any], ctx: Contexto) -> Resultado:
    padrao = texto(args, "padrao", 200)
    pasta = resolver(texto(args, "pasta", padrao="~"))
    if not os.path.isdir(pasta):
        raise ErroDeFerramenta(f"A pasta {pasta} não existe.")
    if e_segredo(pasta):
        raise ErroDeFerramenta("Essa pasta guarda senhas ou chaves. Não busco nela.")
    ctx.informar(f"Procurando {padrao[:40]}", None)
    parar = threading.Event()
    relogio = asyncio.get_running_loop().call_later(LIMITE_BUSCA_S, parar.set)
    try:
        achados, omitidos, completa = await asyncio.to_thread(_varrer, pasta, padrao, parar)
    finally:
        parar.set()     # se a tarefa foi cancelada, a varredura também para
        relogio.cancel()
    achados.sort(reverse=True)
    linhas = [
        f"{caminho}{'/' if bytes_ < 0 else ''} ({'pasta' if bytes_ < 0 else tamanho(bytes_)}, "
        f"{datetime.fromtimestamp(data):%d/%m/%Y})"
        for data, bytes_, caminho in achados[:30]
    ]
    if len(achados) > 30:
        linhas.append(f"[mostrei os 30 mais recentes de {len(achados)}. Refine o padrão ou a pasta]")
    if not completa:
        linhas.append("[a busca parou antes do fim. Escolha uma pasta menor]")
    if omitidos:
        linhas.append(f"[{omitidos} com cara de senha ou chave não foram mostrados]")
    if not achados:
        linhas.insert(0, f"Nada com \"{padrao}\" em {pasta}.")
    # Nome de arquivo baixado também é texto escolhido por outra pessoa.
    return Resultado("\n".join(linhas), externo=True)


def _abrir_para_ler(pedido: str) -> tuple[int, Path]:
    """Abre primeiro e pergunta ao sistema o que foi aberto: trocar um link depois não adianta."""
    caminho = resolver(pedido)
    try:
        descritor = os.open(caminho, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | os.O_NOCTTY)
    except FileNotFoundError:
        raise ErroDeFerramenta(f"O arquivo {caminho} não existe. Use buscar_arquivos.") from None
    except OSError as erro:
        raise ErroDeFerramenta(f"Não deu para abrir {caminho}: {erro.strerror}.") from None
    tipo = os.fstat(descritor).st_mode
    if not stat.S_ISREG(tipo):
        os.close(descritor)
        raise ErroDeFerramenta("Isso é uma pasta. Use buscar_arquivos com o padrão *." if stat.S_ISDIR(tipo)
                               else "Isso não é um arquivo comum.")
    return descritor, Path(os.readlink(f"/proc/self/fd/{descritor}"))


def _criar_ler(maximo: int):
    async def ler(args: dict[str, Any], ctx: Contexto) -> Resultado:
        descritor, real = _abrir_para_ler(texto(args, "caminho"))
        with os.fdopen(descritor, "rb") as arquivo:
            if e_segredo(real):
                aceito = await ctx.confirmar(PedidoConfirmacao(
                    Risco.SEMPRE, "Ler um arquivo que pode ter senha ou chave", visivel(str(real))))
                if not aceito:
                    raise ErroDeFerramenta("A pessoa não autorizou ler esse arquivo.")
            ctx.informar(f"Lendo {real.name[:60]}", None)
            bruto = await asyncio.to_thread(arquivo.read, LIMITE_LEITURA + 1)
        if b"\0" in bruto[:8192]:
            raise ErroDeFerramenta("O arquivo não é de texto. Ofereça abrir com a ferramenta abrir.")
        conteudo = bruto[:LIMITE_LEITURA].decode("utf-8", "replace")
        aviso = "\n[o arquivo passa de 2 MB: só o começo foi lido]" if len(bruto) > LIMITE_LEITURA else ""
        return Resultado(f"Arquivo: {real}\n\n{cortar(conteudo, maximo) or '(vazio)'}{aviso}",
                         externo=True)
    return ler


def _destino(args: dict[str, Any]) -> Path:
    destino = resolver(texto(args, "caminho"))
    if os.path.isdir(destino):
        raise ErroDeFerramenta(f"{destino} é uma pasta. Falta o nome do arquivo.")
    return destino


def _conteudo(args: dict[str, Any]) -> str:
    conteudo = args.get("conteudo")
    if not isinstance(conteudo, str):
        raise ErroDeFerramenta("O argumento 'conteudo' precisa ser um texto.")
    if len(conteudo) > 500_000:
        raise ErroDeFerramenta("O conteúdo passa de 500 mil caracteres.")
    return conteudo


def _risco_escrever(args: dict[str, Any]) -> Risco:
    try:
        destino = _destino(args)
    except ErroDeFerramenta:
        return Risco.MUDA
    # Fora da pasta pessoal ou em configuração oculta, dá para mudar o que roda na máquina.
    livre = destino.is_relative_to(casa()) and not e_sensivel(destino)
    return Risco.MUDA if livre else Risco.SEMPRE


def _descrever_escrever(args: dict[str, Any]) -> tuple[str, str]:
    destino, conteudo = _destino(args), _conteudo(args)
    acao = "Acrescentar ao arquivo" if args.get("acrescentar") is True else (
        "Substituir o arquivo" if os.path.exists(destino) else "Criar o arquivo")
    return f"{acao} {visivel(destino.name)}", f"{visivel(str(destino))}\n\n{visivel(conteudo, linhas=True)}"


def _pasta_de_copias() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state"
    pasta = Path(base) / "sputnik" / "copias"
    pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
    return pasta


def _gravar(destino: Path, conteudo: str, acrescentar: bool) -> Path | None:
    copia = None
    modo = None
    anterior = b""
    if os.path.exists(destino):
        dados = destino.stat()
        if not stat.S_ISREG(dados.st_mode):
            raise ErroDeFerramenta("O destino não é um arquivo comum.")
        if dados.st_size > LIMITE_COPIA:
            raise ErroDeFerramenta("O arquivo atual é grande demais para eu guardar uma cópia antes.")
        modo = stat.S_IMODE(dados.st_mode)
        anterior = destino.read_bytes()
        copia = _pasta_de_copias() / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{destino.name[-150:]}"
        with open(os.open(copia, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as saida:
            saida.write(anterior)
    destino.parent.mkdir(parents=True, exist_ok=True)
    # Grava ao lado e troca de uma vez: quem estiver lendo nunca vê o arquivo pela metade.
    descritor, provisorio = tempfile.mkstemp(dir=destino.parent, prefix=".sputnik-")
    try:
        with open(descritor, "wb") as saida:
            saida.write((anterior if acrescentar else b"") + conteudo.encode("utf-8", "surrogatepass"))
        if modo is None:
            modo = 0o666 & ~_MASCARA
        os.chmod(provisorio, modo)
        os.replace(provisorio, destino)
    except BaseException:
        Path(provisorio).unlink(missing_ok=True)
        raise
    return copia


async def _escrever(args: dict[str, Any], ctx: Contexto) -> Resultado:
    destino, conteudo = _destino(args), _conteudo(args)
    ctx.informar(f"Escrevendo {destino.name[:60]}", None)
    try:
        # Sem cancelar no meio: ou o arquivo inteiro é trocado, ou nada muda.
        copia = await asyncio.shield(asyncio.to_thread(
            _gravar, destino, conteudo, args.get("acrescentar") is True))
    except OSError as erro:
        raise ErroDeFerramenta(f"Não deu para escrever em {destino}: {erro.strerror}.") from None
    aviso = f" O anterior ficou guardado em {copia}." if copia else ""
    return Resultado(f"Arquivo gravado: {destino} ({tamanho(len(conteudo.encode('utf-8', 'surrogatepass')))}).{aviso}")


def _recurso(args: dict[str, Any]) -> str | None:
    try:
        return str(_destino(args))
    except ErroDeFerramenta:
        return None


def criar(config: dict[str, Any]) -> list[Ferramenta]:
    caminho = {"type": "string", "description": "Caminho completo, como ~/Documents/nota.txt"}
    return [
        Ferramenta(
            nome="buscar_arquivos",
            descricao="Procura arquivos e pastas pelo nome. Use quando a pessoa quer achar algo no computador.",
            parametros=objeto({
                "padrao": {"type": "string", "description": "Parte do nome (contrato) ou com curinga (*.pdf)"},
                "pasta": {"type": "string", "description": "Onde procurar: documentos, downloads ou um caminho. Vazio: pasta pessoal"},
            }, ["padrao"]),
            executar=_buscar, risco=Risco.LEITURA, grupo="arquivos", limite_s=30,
        ),
        Ferramenta(
            nome="ler_arquivo",
            descricao="Lê um arquivo de texto do computador. Use quando precisar do conteúdo dele.",
            parametros=objeto({"caminho": caminho}),
            executar=_criar_ler(int(config.get("max_texto_arquivo", 5500))),
            risco=Risco.LEITURA, grupo="arquivos", limite_s=80,
        ),
        Ferramenta(
            nome="escrever_arquivo",
            descricao="Cria ou altera um arquivo de texto, guardando cópia do anterior. Use para salvar algo.",
            parametros=objeto({
                "caminho": caminho,
                "conteudo": {"type": "string", "description": "O texto inteiro do arquivo"},
                "acrescentar": {"type": "boolean", "description": "true para somar ao fim em vez de substituir"},
            }, ["caminho", "conteudo"]),
            executar=_escrever, risco=_risco_escrever, descrever=_descrever_escrever,
            grupo="arquivos", limite_s=30, recurso=_recurso,
        ),
    ]
