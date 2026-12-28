"""Lado do cérebro do poder de root: prepara, descreve e classifica o comando, e chama o executor.

Nada aqui é barreira contra quem já controla a conta do usuário: isso é o polkit e o executor em
`root/`. Aqui se garante que o que a pessoa leu no card é o que roda.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import stat
import time
from pathlib import Path
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco

EXECUTOR = "/usr/local/lib/sputnik/executor-root"
CHAMADA = ["/usr/bin/pkexec", "--disable-internal-agent", EXECUTOR]
ARQUIVO_MODO = Path("/etc/sputnik/modo-root")
BASES_PACMAN = Path("/var/lib/pacman/sync")

# >>> mascarar: igual em root/executor-root (o teste confere)
_CHAVE = r"[\w-]*(?:senha|passw|passphrase|token|secret|segredo|api[_-]?key|private[_-]?key|credential|psk)[\w-]*"
_VALOR = r"""(?:'[^']*'|"[^"]*"|[^\s'"]\S*)"""
_TROCAS = [(re.compile(a, re.I | re.S), b) for a, b in (
    (r"\b(echo|printf)\s[^|]*\|", r"\1 *** |"),
    (r"<<.*", "<<***"),
    (rf"({_CHAVE}['\"]?\s*[=:]\s*){_VALOR}", r"\1***"),
    (rf"((?:\s--?{_CHAVE}|\bpassword|\bsenha)\s+){_VALOR}", r"\1***"),
    (r"((?:authorization:|bearer|basic)\s+)[^'\"]+", r"\1***"),
    (r"(//)[^/\s@]+@", r"\1***@"),
    (r"(\s(?:-u|--user)[\s=]*)[^\s:]+:\S+", r"\1***"),
    (r"(\b(?:useradd|usermod|mysql\w*|mariadb\w*|sshpass)\b.*?\s-p\s*)\S+", r"\1***"))]


def mascarar(argumentos):
    linha = shlex.join(argumentos)
    for padrao, troca in _TROCAS:
        linha = padrao.sub(troca, linha)
    return linha.encode("unicode_escape").decode()


def descrever(argumentos):
    linha = mascarar(argumentos)
    return linha if len(linha) <= 300 else f"{linha[:300]} [... {len(linha)} caracteres]"
# <<< mascarar


# ── o texto da confirmação ──

def _visivel(c: str) -> bool:
    """ASCII imprimível e letras latinas acentuadas. O resto (controle, invisível, alfabetos com
    letras parecidas) aparece como código, para ninguém confirmar o que não está vendo."""
    return " " <= c <= "~" or ("\u00c0" <= c <= "\u024f" and c.isalpha())


def _codigo(c: str) -> str:
    curto = {"\n": r"\n", "\t": r"\t", "\r": r"\r"}.get(c)
    return curto or (f"\\x{ord(c):02x}" if ord(c) < 128 else f"\\U{ord(c):08x}")


def citar(argumento: str) -> str:
    """Um argumento em sintaxe do bash: colado num terminal, vira exatamente o mesmo argumento."""
    if all(_visivel(c) for c in argumento):
        return shlex.quote(argumento)
    corpo = "".join({"\\": r"\\", "'": r"\'"}.get(c, c) if _visivel(c) else _codigo(c) for c in argumento)
    return f"$'{corpo}'"


def comando_exato(argumentos: list[str]) -> str:
    return " ".join(citar(a) for a in argumentos)


# ── o que o comando é de verdade ──

_SHELLS = {"sh", "bash", "zsh", "dash", "fish", "ksh"}
_ESCALADORES = {"sudo", "doas", "pkexec", "run0"}
_AUR = {"makepkg", "yay", "paru", "pikaur", "trizen", "aura", "pacaur", "aurutils"}
_AUR_NO_TEXTO = re.compile(rf"(?:^|[\s;&|(/'\"])(?:{'|'.join(sorted(_AUR))})(?=$|[\s;&|)'\"])")
_PACOTES = re.compile(r"\b(?:pacman|paccache|pacman-key|pacman-db-upgrade)\b")
# envoltório -> (opções sozinhas, opções com valor à parte, argumentos antes do comando)
_ENVOLTORIOS = {
    "env": (r"(?:LANG|LC_\w+|TERM|NO_COLOR)=[\w.-]*", r"(?!)", 0),
    "nice": (r"-n-?\d+|--adjustment=-?\d+|-\d+", r"-n", 0),
    "ionice": (r"-[cn]\d", r"-[cn]", 0),
    "timeout": (r"-[ks]\w+|--foreground", r"-[ks]", 1),
    "nohup": (r"(?!)", r"(?!)", 0),
    "setsid": (r"-[wf]", r"(?!)", 0),
    "stdbuf": (r"-[ioe][L0]", r"(?!)", 0),
    "time": (r"-p", r"(?!)", 0),
}


def _nome(programa: str) -> str:
    """O nome curto, só para programas das pastas do sistema. Os demais continuam com o caminho."""
    pasta, _, nome = programa.rpartition("/")
    return nome if pasta in ("", "/usr/bin", "/bin", "/usr/sbin", "/sbin") else programa


def _miolo(argumentos: list[str]) -> int | None:
    """Posição do programa de verdade, depois de env, nice e parecidos. None se não der para saber."""
    i = 0
    while i < len(argumentos) and (regra := _ENVOLTORIOS.get(_nome(argumentos[i]))):
        sozinha, com_valor, antes = regra
        i += 1
        while i < len(argumentos):
            if re.fullmatch(sozinha, argumentos[i]):
                i += 1
            elif re.fullmatch(com_valor, argumentos[i]):
                i += 2
            else:
                break
        i += antes
        if i < len(argumentos) and (argumentos[i].startswith("-") or "=" in argumentos[i]):
            return None
    return i if i < len(argumentos) else None


def comandos(argumentos: list[str]) -> list[list[str]] | None:
    """Os comandos simples que vão rodar, ou None quando não dá para ter certeza."""
    i = _miolo(argumentos)
    if i is None:
        return None
    resto = argumentos[i:]
    if _nome(resto[0]) not in _SHELLS:
        return [resto]
    if len(resto) != 3 or resto[1] != "-c" or re.search(r"[^ -~]|[$`\\<>(){}*?\[\]~#!]", resto[2]):
        return None
    leitor = shlex.shlex(resto[2], posix=True, punctuation_chars="&|;")
    leitor.whitespace_split = True
    achados: list[list[str]] = [[]]
    try:
        for parte in leitor:
            if parte in ("&&", "||", ";", "|"):
                achados.append([])
            elif set(parte) <= set("&|;"):
                return None
            else:
                achados[-1].append(parte)
    except ValueError:
        return None
    saida: list[list[str]] = []
    for c in filter(None, achados):
        dentro = comandos(c)
        if dentro is None:
            return None
        saida += dentro
    return saida or None


# ── risco ──
# Lista do que é conhecido e contido. Todo o resto, inclusive o que não foi entendido, confirma sempre.

_SENSIVEL = re.compile(r"shadow|sudoers|passw|ssh|gnupg|private|secret|token|credential|\.key|\.pem|\.\.|"
                       r"system-connections|wireguard|iwd|polkit", re.I)
_LEGIVEL = r"/(?:etc|usr|var/log|sys)/.*|/proc/[a-z]+"
_NADA = r"(?!)"
_SIMPLES = {  # programa -> (opções, demais argumentos)
    "ls": (r"-[alhRtrSd1]+", _LEGIVEL + r"|/\w*"), "cat": (r"-[nAb]+", _LEGIVEL), "stat": (_NADA, _LEGIVEL),
    "head": (r"-n|-n?\d+", _LEGIVEL + r"|\d+"), "tail": (r"-n|-n?\d+", _LEGIVEL + r"|\d+"),
    "df": (r"-[hTi]+", r"/.*"), "du": (r"-[shxcd]+\d*|--max-depth=\d+", r"/.*"),
    "lsblk": (r"-[fap]+", r"/dev/\w+"), "blkid": (_NADA, r"/dev/\w+"), "free": (r"-[hmg]+", _NADA),
    "lspci": (r"-[vnkt]+", _NADA), "lsusb": (r"-[vt]+", _NADA), "dmidecode": (r"-t|-q", r"\w+"),
    "smartctl": (r"-[aiHx]", r"/dev/\w+"), "ss": (r"-[tulpnaw]+", _NADA), "dmesg": (r"-[TtHkx]+|--level=[\w,]+", _NADA),
    "ip": (r"-(?:br|c|4|6)", r"a|addr|address|link|r|route|neigh|show"),
    "journalctl": (r"-[bxeukrnp]+|-n\d+|--no-pager|--(?:since|until)=.+", r"[\w@.:-]+"),
    "id": (_NADA, _NADA), "whoami": (_NADA, _NADA), "uname": (r"-a|-r", _NADA), "uptime": (_NADA, _NADA),
    "true": (_NADA, _NADA), "updatedb": (_NADA, _NADA),
    "timedatectl": (_NADA, r"status|set-ntp|set-timezone|true|[A-Z]\w+/[\w/]+"),
    "mkdir": (r"-p", r"/(?:opt|srv|mnt|media)/.+"),
}
_VERBOS_LEITURA = {"status", "show", "cat", "is-active", "is-enabled", "is-failed", "list-units", "list-timers",
                   "list-unit-files", "list-sockets", "daemon-reload"}
_VERBOS_MUDA = {"start", "stop", "restart", "reload", "enable", "disable", "try-restart", "reload-or-restart"}
_UNIDADES = re.compile(r"(?:bluetooth|cups|ollama|fstrim|plocate-updatedb|man-db|reflector|upower|"
                       r"power-profiles-daemon|systemd-timesyncd)(?:\.(?:service|timer|socket))?")


def _contido(comando: list[str]) -> bool:
    programa, resto = _nome(comando[0]), comando[1:]
    opcoes = [a for a in resto if a.startswith("-")]
    nomes = [a for a in resto if not a.startswith("-")]
    if programa == "pacman":
        operacao = [o for o in opcoes if re.fullmatch(r"-[A-Z][a-z]*", o)]
        demais = set(opcoes) - set(operacao) - {"--noconfirm", "--needed", "--asdeps", "--noprogressbar"}
        return (len(operacao) == 1 and not demais
                and re.fullmatch(r"-Q[a-z]*|-S[silgq]*|-F[lxq]*", operacao[0]) is not None
                and all(re.fullmatch(r"(?:[\w-]+/)?[\w@+][\w@.+-]*", n) for n in nomes))
    if programa == "systemctl":
        if set(opcoes) - {"--now", "--no-pager", "-q", "--quiet", "-l", "--full", "--failed", "-a", "--all"} or not nomes:
            return False
        verbo, unidades = nomes[0], nomes[1:]
        return verbo in _VERBOS_LEITURA or (
            verbo in _VERBOS_MUDA and bool(unidades) and all(_UNIDADES.fullmatch(u) for u in unidades))
    if programa not in _SIMPLES:
        return False
    regra_opcao, regra_nome = _SIMPLES[programa]
    return all(re.fullmatch(regra_opcao, o) for o in opcoes) and all(
        re.fullmatch(regra_nome, n) and not ("/" in n and _SENSIVEL.search(n)) for n in nomes)


def calcular_risco(argumentos: list[str]) -> Risco:
    achados = comandos(argumentos)
    return Risco.ROOT if achados and all(_contido(c) for c in achados) else Risco.SEMPRE


# ── preparo ──

def _transacao(pacman: list[str]) -> bool:
    return not any(re.fullmatch(r"-[QFTV]\w*|-S\w*[silg]\w*|--(?:query|files|deptest|version|help)", a) for a in pacman[1:])


def preparar(args: dict[str, Any]) -> tuple[str, ...]:
    """Valida e devolve o comando final. Só depende da entrada: o que `descrever` mostra é o que roda."""
    argumentos = args.get("argumentos")
    if not isinstance(argumentos, list) or not argumentos or not all(isinstance(a, str) for a in argumentos):
        raise ErroDeFerramenta('Mande o comando como lista de textos, por exemplo ["pacman", "-S", "--needed", "htop"].')
    argumentos = list(argumentos)
    try:
        tamanho = sum(len(a.encode()) for a in argumentos)
    except UnicodeEncodeError:
        raise ErroDeFerramenta("O comando tem caracteres inválidos.") from None
    if any("\0" in a for a in argumentos) or tamanho > 16_000:
        raise ErroDeFerramenta("O comando tem caracteres inválidos ou é longo demais.")
    if not argumentos[0].strip() or ("/" in argumentos[0] and not argumentos[0].startswith("/")):
        raise ErroDeFerramenta("O primeiro item é o programa: só o nome, ou o caminho completo.")
    if len(argumentos) == 1 and re.search(r"\s", argumentos[0]):
        raise ErroDeFerramenta("Separe o programa e cada argumento em itens da lista. Isto não é uma linha de shell.")
    achados = comandos(argumentos) or [argumentos]
    nomes = {_nome(c[0]) for c in achados}
    if nomes & _ESCALADORES:
        raise ErroDeFerramenta("Não use sudo nem parecidos: o comando já roda como administrador.")
    if any(_nome(c[0]) not in ("pacman", "systemctl", *_SIMPLES) and any(_AUR_NO_TEXTO.search(a) for a in c)
           for c in achados):
        raise ErroDeFerramenta(
            "Pacote do AUR executa código de terceiros e nunca é montado como administrador. Avise a pessoa "
            "disso e, se ela quiser, monte com o usuário comum.")
    i = _miolo(argumentos)
    if i is not None and _nome(argumentos[i]) == "pacman" and "--noconfirm" not in argumentos and _transacao(argumentos[i:]):
        argumentos.insert(i + 1, "--noconfirm")  # sem terminal ele não pode perguntar; aparece na confirmação
    return tuple(argumentos)


def dias_da_base() -> int | None:
    datas = [p.stat().st_mtime for p in BASES_PACMAN.glob("*.db")]
    return int((time.time() - max(datas)) / 86400) if datas else None


def _avisos(argumentos: tuple[str, ...]) -> list[str]:
    avisos = []
    for c in comandos(list(argumentos)) or []:
        if _nome(c[0]) == "pacman":
            curtas = "".join(a[1:] for a in c[1:] if re.fullmatch(r"-[A-Za-z]+", a))
            if "S" in curtas and "u" in curtas:
                avisos.append("isto atualiza o sistema inteiro")
            elif "S" in curtas and "y" in curtas:
                avisos.append("atualizar a lista sem atualizar o sistema pode quebrar programas")
            elif "S" in curtas and _transacao(c) and (dias := dias_da_base() or 0) > 14:
                avisos.append(f"a lista de pacotes tem {dias} dias e a instalação pode falhar")
            elif "U" in curtas:
                avisos.append("pacote de fora dos repositórios oficiais")
    interpretado = any(re.fullmatch(r"(?:.*/)?(?:\w*sh|python[\d.]*|perl|ruby|node|lua)", a) for a in argumentos)
    for a in argumentos if interpretado else argumentos[:1]:
        if a.startswith("/") and os.path.isfile(a) and os.access(a, os.W_OK):
            avisos.append(f"{citar(a)} pode ser alterado por qualquer programa seu antes de rodar")
    return avisos


def _descrever(args: dict[str, Any]) -> tuple[str, str]:
    argumentos = preparar(args)
    motivo = " ".join(str(args.get("motivo") or "").split())
    motivo = "".join(c if _visivel(c) else "?" for c in motivo)[:140] or "sem motivo informado"
    avisos = _avisos(argumentos)
    atencao = f"Atenção: {'; '.join(avisos)}. " if avisos else ""
    return f"{atencao}Como administrador: {motivo}", comando_exato(list(argumentos))


def _risco(args: dict[str, Any]) -> Risco:
    try:
        return calcular_risco(list(preparar(args)))
    except ErroDeFerramenta:
        return Risco.SEMPRE


def _recurso(args: dict[str, Any]) -> str | None:
    argumentos = args.get("argumentos")
    return "pacman" if isinstance(argumentos, list) and any(_PACOTES.search(str(a)) for a in argumentos) else None


# ── execução ──

def modo_root() -> str:
    """O modo em vigor, do arquivo que só o root escreve. A configuração do usuário não vale para isso."""
    try:
        if ARQUIVO_MODO.stat().st_uid == 0 and (modo := ARQUIVO_MODO.read_text().strip()) in ("senha", "clique", "livre"):
            return modo
    except OSError:
        pass
    return "senha"


def executor_instalado() -> bool:
    try:
        s = os.stat(EXECUTOR)
    except OSError:
        return False
    return s.st_uid == 0 and stat.S_ISREG(s.st_mode) and not s.st_mode & 0o022


def _recusa(codigo: int | None, erro: str) -> str:
    if codigo == 126:
        return "A pessoa fechou a janela de senha. Nada foi executado. Não tente de novo sem ela pedir."
    if "No authentication agent" in erro:
        return "Nenhum programa de senha está ativo nesta sessão, então o sistema não tem como autorizar. Nada foi executado."
    if "Not authorized" in erro:
        return "O sistema não autorizou: senha errada ou sessão inativa. Nada foi executado."
    if "descricao" in erro or "pedido" in erro:
        return "O executor de root instalado é de outra versão. É preciso rodar sistema/instalar de novo."
    return f"O comando não pôde ser iniciado como administrador (código {codigo}). {erro.strip()[-300:]}"


def criar_ferramentas_root(config: dict[str, Any]) -> list[Ferramenta]:
    limite = float(config.get("limite_s", 60))
    limite_pacotes = float(config.get("limite_pacotes_s", 1800))
    limite_senha = float(config.get("limite_senha_s", 120))
    porta = asyncio.Lock()  # uma janela de senha por vez

    async def executar(args: dict[str, Any], contexto: Contexto) -> Resultado:
        argumentos = list(preparar(args))
        if not executor_instalado():
            raise ErroDeFerramenta("O executor de root não está instalado. A pessoa precisa rodar sistema/instalar.")
        pacotes = _recurso({"argumentos": argumentos}) is not None
        teto, folga = (limite_pacotes, 120.0) if pacotes else (limite, 10.0)
        pedido = json.dumps({"argumentos": argumentos, "limite": teto, "folga": folga}).encode() + b"\n"
        processo = None
        try:
            async with porta:
                contexto.informar("Esperando a autorização do sistema", None)
                # Ambiente mínimo: o pkexec recusa valores estranhos em LANG e SHELL.
                processo = await asyncio.create_subprocess_exec(
                    *CHAMADA, descrever(argumentos), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE, cwd="/", env={"LANG": "C.UTF-8", "PATH": "/usr/bin"}, limit=1 << 20)
                processo.stdin.write(pedido)
                try:
                    primeira = await asyncio.wait_for(processo.stdout.readline(), limite_senha)
                except TimeoutError:
                    raise ErroDeFerramenta("Ninguém digitou a senha a tempo. Nada foi executado.") from None
            if not primeira:
                erro = (await processo.stderr.read()).decode(errors="replace")
                raise ErroDeFerramenta(_recusa(await processo.wait(), erro))
            fim = json.loads(primeira)
            if "motivo" not in fim:
                contexto.informar("Executando como administrador", None)
                fim = json.loads(await asyncio.wait_for(processo.stdout.readline(), teto + folga + 30) or "{}")
        except (TimeoutError, ValueError):
            raise ErroDeFerramenta("O executor de root não respondeu como esperado. Confira com: sputnik logs root") from None
        finally:
            if processo and processo.returncode is None:
                tarefa = asyncio.create_task(_encerrar(processo, folga + 15))
                _encerrando.add(tarefa)
                tarefa.add_done_callback(_encerrando.discard)
                await asyncio.shield(tarefa)
        return _resultado(fim, pacotes, teto)

    return [Ferramenta(
        nome="executar_root",
        descricao="Executa um comando como administrador (root). Use para instalar pacote do repositório oficial, "
                  "cuidar de serviços do sistema ou mudar algo fora da pasta da pessoa. Mande a lista de argumentos, "
                  "sem sudo e sem shell. O comando não pode fazer perguntas.",
        parametros={
            "type": "object",
            "properties": {
                "argumentos": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                               "description": 'Programa e argumentos, um por item. Ex.: ["pacman", "-S", "--needed", "htop"]'},
                "motivo": {"type": "string", "description": "O que isto faz, numa frase curta, para a pessoa ler."},
            },
            "required": ["argumentos", "motivo"],
        },
        executar=executar, risco=_risco, descrever=_descrever, recurso=_recurso, grupo="root", demorada=True,
        limite_s=limite_senha + limite_pacotes + 180,
    )]


_encerrando: set[asyncio.Task[None]] = set()


async def _encerrar(processo: asyncio.subprocess.Process, espera: float) -> None:
    """Na espera da senha o pkexec ainda aceita sinal nosso. Depois ele é do root, e quem encerra o
    comando e os filhos é o executor, ao ver a entrada fechada."""
    processo.stdin.close()
    try:
        processo.terminate()
    except (PermissionError, ProcessLookupError):
        pass
    try:
        await asyncio.wait_for(processo.communicate(), espera)
    except (TimeoutError, ValueError):
        pass


def _resultado(fim: dict[str, Any], pacotes: bool, teto: float) -> Resultado:
    motivo, codigo, saida = fim.get("motivo"), fim.get("codigo"), str(fim.get("saida", "")).strip()
    frases = {
        "fim": "Terminou sem erro." if codigo == 0 else f"Falhou, com código {codigo}.",
        "tempo": f"Passou de {teto:.0f} segundos e foi encerrado, com os processos filhos.",
        "cancelado": "Foi cancelado e encerrado.",
        "nao_executou": "Não chegou a ser executado.",
        "preso": "Passou do tempo, e algum processo não aceitou ser encerrado. Avise a pessoa.",
    }
    texto = [frases.get(motivo, "O executor terminou sem dizer o resultado. Não afirme que deu certo.")]
    ok = motivo == "fim" and codigo == 0
    if not ok and re.search(r"\[[yYsS]/[nN]\]|password|senha|not a tty|terminal", saida):
        texto.append("Parece que ele quis fazer uma pergunta, e comandos assim não têm como responder.")
    if not ok and pacotes and re.search(r"404|failed retrieving|failed to synchronize|could not be found", saida):
        texto.append("A lista de pacotes deve estar velha. Atualizar o sistema inteiro é decisão da pessoa: pergunte.")
    if fim.get("cortada"):
        texto.append("A saída era longa e foi cortada no meio.")
    # Registros e arquivos lidos podem trazer texto escrito por terceiros.
    return Resultado("\n".join(texto + ([f"Saída:\n{saida}"] if saida else [])), ok=ok, externo=not pacotes)
