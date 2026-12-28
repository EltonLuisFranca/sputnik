"""Entrega tarefas complexas ao Claude Code instalado e leva cada permissão dele ao card.

Fala direto com `claude -p` em stream-json. Os pedidos de permissão chegam por
`--permission-prompt-tool stdio`, o mesmo canal que o Agent SDK oficial usa. Se esse canal
mudar, o Claude nega o que precisaria de permissão: a falha é para o lado seguro.
"""

from __future__ import annotations

import asyncio
import contextlib
import difflib
import json
import logging
import os
import re
import shutil
import signal
import time
import uuid
from pathlib import Path
from typing import Any

from cerebro.contratos import (
    Contexto,
    ErroDeFerramenta,
    Ferramenta,
    PedidoConfirmacao,
    Resultado,
    Risco,
)

log = logging.getLogger(__name__)

FERRAMENTAS = "Bash,Read,Edit,Write,Glob,Grep,WebFetch,WebSearch"

# As configurações do usuário não são lidas (veja _comando); estas regras valem só nesta execução.
# Tudo o que não for leitura dentro da pasta já pergunta. As de `ask` cobrem o que o Claude trataria
# como leitura livre: docker equivale a root, e arquivos de chave sairiam da máquina.
REGRAS = {
    "permissions": {
        "ask": [
            "Bash(*docker*)", "Bash(*podman*)",
            "Bash(*.env*)", "Bash(*.pem*)", "Bash(*.key*)", "Bash(*id_rsa*)", "Bash(*id_ed25519*)",
            "Read(**/.env)", "Read(**/.env.*)", "Read(**/*.pem)", "Read(**/*.key)", "Read(**/id_*)",
        ],
        "deny": [
            f"Bash({programa}{resto})"
            for programa in ("sudo", "pkexec", "doas", "su", "run0")
            for resto in ("", " *")
        ],
    }
}

VIRAR_ROOT = re.compile(r"(?<![\w.-])(?:sudo|pkexec|doas|run0)(?![\w.-])|(?:^|[;&|(`\"'\s/])su(?=\s|$)")

INSTRUCOES = (
    "Você recebe tarefas de um assistente de voz local. Responda em português do Brasil. Termine com "
    "um resumo curto, em texto simples, do que descobriu ou fez, para ser lido em voz alta. Cada "
    "alteração é mostrada à pessoa para confirmar: se ela recusar, não tente por outro caminho. "
    "Comandos de administrador são proibidos: se precisar de um, diga qual no resumo. Se a pasta "
    "tiver um CLAUDE.md, leia antes de começar."
)

_HOME = Path.home()
PASTAS_PROIBIDAS = [
    _HOME / p
    for p in (
        ".ssh", ".gnupg", ".pki", ".password-store", ".aws", ".azure", ".kube", ".docker", ".claude",
        ".mozilla", ".thunderbird", ".config/google-chrome", ".config/chromium",
        ".config/BraveSoftware", ".config/vivaldi", ".config/microsoft-edge", ".config/gh",
        ".config/gcloud", ".config/Bitwarden", ".config/1Password", ".config/keepassxc",
        ".config/sputnik", ".local/share/keyrings", ".local/share/sputnik", ".local/state/sputnik",
    )
] + [Path(p) for p in ("/etc", "/root", "/boot", "/proc", "/sys", "/dev", "/run/user", "/var/lib")]


def validar_pasta(texto: str) -> Path:
    if not texto or not texto.strip():
        raise ErroDeFerramenta("Diga em qual pasta o Claude deve trabalhar, com o caminho completo.")
    pasta = (_HOME / Path(texto.strip()).expanduser()).resolve()
    if not pasta.is_dir():
        raise ErroDeFerramenta(f"A pasta {pasta} não existe.")
    if _HOME.resolve().is_relative_to(pasta):
        raise ErroDeFerramenta(
            "Não envio a pasta pessoal inteira ao Claude. Escolha a pasta do projeto."
        )
    for proibida in PASTAS_PROIBIDAS:
        if pasta.is_relative_to(proibida) or proibida.is_relative_to(pasta):
            raise ErroDeFerramenta(f"A pasta {pasta} pode conter senhas ou chaves. Escolha outra.")
    return pasta


class ClaudeCode:
    def __init__(self, config: dict[str, Any]) -> None:
        self._executavel = config.get("executavel", "")
        self._modelo = config.get("modelo", "")  # vazio: o padrão da conta
        self._limite_s = float(config.get("limite_min", 30)) * 60
        self._max_resposta = int(config.get("max_resposta", 6000))
        estado = Path(os.environ.get("XDG_STATE_HOME") or _HOME / ".local/state")
        self._arquivo_sessoes = estado / "sputnik" / "claude_sessoes.json"

    def ferramenta(self) -> Ferramenta:
        return Ferramenta(
            nome="chamar_claude",
            descricao=(
                "Entrega uma tarefa complexa ao Claude Code, um assistente mais forte que lê e altera "
                "arquivos, programa e pesquisa. Use para código, projetos, análise longa ou quando "
                "você não der conta. Escreva a tarefa completa: ele não vê esta conversa."
            ),
            parametros={
                "type": "object",
                "properties": {
                    "tarefa": {
                        "type": "string",
                        "description": "O pedido detalhado: objetivo, contexto, limites e o que "
                        "entregar no fim.",
                    },
                    "pasta": {
                        "type": "string",
                        "description": "Caminho completo da pasta de trabalho. Dispensável ao continuar.",
                    },
                    "continuar": {
                        "type": "string",
                        "description": "Código da sessão, que veio na resposta anterior, ou 'ultima'. "
                        "Vazio começa do zero.",
                    },
                },
                "required": ["tarefa"],
            },
            executar=self._executar,
            risco=Risco.MUDA,
            descrever=self._descrever,
            grupo="claude",
            demorada=True,
            limite_s=self._limite_s + 60,  # o limite de verdade é o daqui, que encerra os processos
            recurso=self._recurso,
        )

    # --- argumentos -------------------------------------------------------------------------

    def _preparar(self, args: dict[str, Any]) -> tuple[str, Path, str | None]:
        """(texto enviado, pasta, id completo da sessão). O card e a execução usam a mesma função."""
        texto = str(args.get("tarefa") or "").strip()
        if not texto:
            raise ErroDeFerramenta("Falta a tarefa que o Claude deve fazer.")
        if texto.startswith("/"):  # não deixa o texto virar um comando do Claude Code
            texto = "Tarefa: " + texto
        pedida = str(args.get("continuar") or "").strip().lower()
        if pedida in ("", "false", "none", "null", "não", "nao"):
            return texto, validar_pasta(str(args.get("pasta") or "")), None

        sessoes = self._sessoes()
        achadas = list(sessoes)[-1:] if pedida in ("ultima", "última", "true") else [
            s for s in sessoes if s.startswith(pedida)
        ]
        if len(achadas) != 1:
            raise ErroDeFerramenta(
                "Não encontrei essa sessão do Claude. Comece uma nova, sem o campo continuar."
            )
        pasta = validar_pasta(sessoes[achadas[0]])
        if args.get("pasta") and validar_pasta(str(args["pasta"])) != pasta:
            raise ErroDeFerramenta(f"Essa sessão é da pasta {pasta}. Para outra pasta, comece uma nova.")
        return texto, pasta, achadas[0]

    def _descrever(self, args: dict[str, Any]) -> tuple[str, str]:
        texto, pasta, sessao = self._preparar(args)
        detalhe = f"Pasta: {pasta}\n"
        if sessao:
            detalhe += f"Continua a sessão: {sessao[:8]}\n"
        detalhe += (
            "Vai para a Anthropic, pela sua conta: o texto abaixo e o que o Claude ler nessa pasta.\n\n"
            + texto
        )
        return f"Entregar ao Claude Code: {_curto(texto, 80)}", detalhe

    def _recurso(self, args: dict[str, Any]) -> str | None:
        try:
            return str(self._preparar(args)[1])
        except ErroDeFerramenta:
            return None

    def _sessoes(self) -> dict[str, str]:
        try:
            dados = json.loads(self._arquivo_sessoes.read_text())
            return {str(k): str(v) for k, v in dados.items()}
        except (OSError, ValueError, AttributeError):
            return {}

    def _guardar_sessao(self, sessao: str, pasta: Path) -> None:
        sessoes = self._sessoes()
        sessoes.pop(sessao, None)
        sessoes[sessao] = str(pasta)
        try:
            self._arquivo_sessoes.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            novo = self._arquivo_sessoes.with_suffix(".tmp")
            novo.write_text(json.dumps(dict(list(sessoes.items())[-30:])))
            novo.chmod(0o600)
            novo.replace(self._arquivo_sessoes)
        except OSError as erro:
            log.warning("não guardei a sessão do Claude: %s", erro)

    # --- processo ---------------------------------------------------------------------------

    def _achar_executavel(self) -> str:
        # O serviço do usuário não herda o PATH do terminal, daí os lugares comuns de instalação.
        candidatos = [self._executavel and str(Path(self._executavel).expanduser())]
        if not self._executavel:
            candidatos = [
                shutil.which("claude"),
                _HOME / ".local/bin/claude",
                _HOME / ".claude/local/claude",
                *sorted(
                    [*_HOME.glob(".config/nvm/versions/node/*/bin/claude"),
                     *_HOME.glob(".nvm/versions/node/*/bin/claude")],
                    key=lambda p: p.stat().st_mtime, reverse=True,
                ),
                "/usr/local/bin/claude",
            ]
        for c in candidatos:
            if c and os.access(c, os.X_OK):
                return str(c)
        raise ErroDeFerramenta(
            "O Claude Code não está instalado, ou não o encontrei. Instale-o ou indique o caminho em "
            "[claude] executavel, na configuração."
        )

    def _comando(self, executavel: str, sessao: str | None) -> list[str]:
        comando = [
            executavel, "-p", "--input-format=stream-json", "--output-format=stream-json", "--verbose",
            "--permission-prompt-tool=stdio", "--permission-mode=manual",
            # Ignora configurações, permissões liberadas, ganchos, plugins e MCPs do usuário e do
            # projeto, e prende as ferramentas de arquivo na pasta. O login da conta continua valendo.
            "--restricted", "--setting-sources=", "--strict-mcp-config", "--disable-slash-commands",
            f"--tools={FERRAMENTAS}",
            "--settings", json.dumps(REGRAS),
            f"--append-system-prompt={INSTRUCOES}",
        ]
        if self._modelo:
            comando.append(f"--model={self._modelo}")
        if sessao:
            comando.append(f"--resume={sessao}")
        return comando

    @staticmethod
    def _ambiente(executavel: str, marca: str) -> dict[str, str]:
        # Sem as variáveis do Claude: uma chave de API ali trocaria a conta do usuário por cobrança
        # avulsa, e outras mudam o modo de permissão.
        manter = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN")
        ambiente = {
            k: v for k, v in os.environ.items()
            if k in manter or not k.startswith(("CLAUDE", "ANTHROPIC"))
        }
        ambiente["PATH"] = f"{ambiente.get('PATH', '/usr/bin')}:{Path(executavel).parent}"
        ambiente |= {
            "SPUTNIK_EXECUCAO": marca,
            "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
            "CLAUDE_CODE_DISABLE_ARTIFACT": "1",
            "CLAUDE_CODE_MAX_RETRIES": "5",
            "DISABLE_AUTOUPDATER": "1",
        }
        return ambiente

    async def _executar(self, args: dict[str, Any], ctx: Contexto) -> Resultado:
        texto, pasta, sessao = self._preparar(args)
        executavel = self._achar_executavel()
        marca = uuid.uuid4().hex
        ctx.informar("Chamando o Claude", None)
        try:
            proc = await asyncio.create_subprocess_exec(
                *self._comando(executavel, sessao),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=pasta,
                env=self._ambiente(executavel, marca),
                start_new_session=True,
                limit=64 * 1024 * 1024,  # uma mensagem por linha, e um arquivo inteiro cabe nela
            )
        except OSError as erro:
            raise ErroDeFerramenta(f"Não consegui abrir o Claude Code: {erro.strerror}.") from erro
        conversa = _Conversa(proc, ctx, pasta, lambda s: self._guardar_sessao(s, pasta))
        try:
            async with asyncio.timeout(self._limite_s):
                fim = await conversa.rodar(texto)
                proc.stdin.close()  # deixa ele gravar a sessão e sair sozinho
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(proc.wait(), 5)
        except TimeoutError:
            codigo = f" Dá para continuar com a sessão {conversa.sessao[:8]}." if conversa.sessao else ""
            raise ErroDeFerramenta(
                f"O Claude passou do limite de {self._limite_s / 60:g} minutos e foi encerrado. "
                f"O que ele já tinha alterado continua alterado.{codigo}"
            ) from None
        finally:
            await asyncio.shield(_encerrar(proc, marca))
        return self._resultado(fim, conversa)

    def _resultado(self, fim: dict[str, Any], conversa: _Conversa) -> Resultado:
        texto = str(fim.get("result") or "; ".join(map(str, fim.get("errors") or [])) or "").strip()
        if fim.get("is_error"):
            conhecido = _erro_conhecido(texto, conversa.categoria_erro, fim)
            if conhecido:
                raise ErroDeFerramenta(conhecido)
            return Resultado(f"O Claude parou com erro: {_curto(texto, 500)}", ok=False, externo=True)
        if len(texto) > self._max_resposta:
            texto = texto[: self._max_resposta] + "\n[resposta cortada]"
        cabecalho = f"[Claude Code, sessão {conversa.sessao[:8]}]"
        if conversa.recusas:
            cabecalho += f" [{conversa.recusas} ação(ões) não autorizada(s)]"
        return Resultado(f"{cabecalho}\n{texto or 'Terminou sem escrever resposta.'}", externo=True)


class _Conversa:
    """Uma execução: manda o texto, acompanha os passos e responde às permissões."""

    def __init__(self, proc, ctx: Contexto, pasta: Path, ao_abrir) -> None:
        self._proc, self._ctx, self._pasta, self._ao_abrir = proc, ctx, pasta, ao_abrir
        self.sessao = ""
        self.categoria_erro = ""
        self.recusas = 0
        self._stderr = b""
        self._pedidos: dict[str, asyncio.Task] = {}
        self._um_card_por_vez = asyncio.Lock()
        self._mensagem: tuple[str, list[dict]] = ("", [])

    async def rodar(self, texto: str) -> dict[str, Any]:
        leitor = asyncio.create_task(self._ler_stderr())
        try:
            await self._enviar({
                "type": "user", "message": {"role": "user", "content": texto},
                "parent_tool_use_id": None, "session_id": "",
            })
            async for linha in self._proc.stdout:
                try:
                    msg = json.loads(linha)
                except ValueError:
                    continue
                if isinstance(msg, dict) and (fim := self._receber(msg)) is not None:
                    return fim
            await self._proc.wait()
            await leitor
            log.error("claude saiu sem resultado (código %s)", self._proc.returncode)
            raise ErroDeFerramenta(
                "O Claude Code fechou antes de terminar. "
                + _curto(self._stderr.decode(errors="replace"), 300),
                externo=True,
            )
        finally:
            for tarefa in [leitor, *self._pedidos.values()]:
                tarefa.cancel()

    async def _ler_stderr(self) -> None:
        while pedaco := await self._proc.stderr.read(4096):
            self._stderr = (self._stderr + pedaco)[-2000:]

    async def _enviar(self, msg: dict[str, Any]) -> None:
        with contextlib.suppress(ConnectionError):  # se ele fechou, o fim do stdout conta a história
            self._proc.stdin.write(json.dumps(msg).encode() + b"\n")
            await self._proc.stdin.drain()

    def _receber(self, msg: dict[str, Any]) -> dict[str, Any] | None:
        tipo = msg.get("type")
        if tipo == "result":
            return msg
        if tipo == "system" and msg.get("subtype") == "init":
            if msg.get("permissionMode") not in ("default", "manual"):
                raise ErroDeFerramenta(
                    "O Claude Code abriu num modo que não pede permissão, então cancelei."
                )
            self.sessao = str(msg.get("session_id", ""))
            self._ao_abrir(self.sessao)
            self._ctx.informar("Claude está pensando", None)
        elif tipo == "system" and msg.get("subtype") == "api_retry":
            self._ctx.informar("Sem resposta do Claude, tentando de novo", None)
        elif tipo == "system" and msg.get("subtype") == "permission_denied":
            self.recusas += 1
        elif tipo == "assistant":
            self.categoria_erro = str(msg.get("error") or "")
            self._passo(msg.get("message") or {})
        elif tipo == "control_request":
            id_ = str(msg.get("request_id"))
            self._pedidos[id_] = asyncio.create_task(self._responder(id_, msg.get("request") or {}))
        elif tipo == "control_cancel_request":
            if tarefa := self._pedidos.pop(str(msg.get("request_id")), None):
                tarefa.cancel()
        return None

    def _passo(self, mensagem: dict[str, Any]) -> None:
        usos = [b for b in mensagem.get("content") or [] if b.get("type") == "tool_use"]
        if not usos:
            return
        # Cada bloco chega separado, com o mesmo id de mensagem: junta para contar os arquivos.
        id_ = str(mensagem.get("id"))
        if self._mensagem[0] == id_:
            usos = self._mensagem[1] + usos
        self._mensagem = (id_, usos)
        self._ctx.informar(_descrever_passo(usos), None)

    async def _responder(self, id_: str, pedido: dict[str, Any]) -> None:
        if pedido.get("subtype") != "can_use_tool":
            corpo = {"subtype": "error", "request_id": id_, "error": "pedido não suportado"}
        else:
            nome, entrada = str(pedido.get("tool_name")), pedido.get("input") or {}
            try:
                motivo = await self._decidir(nome, entrada)
            except Exception:
                log.exception("falha ao pedir confirmação de uma ação do Claude")
                motivo = "Não foi possível perguntar à pessoa."
            if motivo is None:
                decisao = {"behavior": "allow", "updatedInput": entrada}
            else:
                self.recusas += 1
                decisao = {"behavior": "deny", "message": motivo}
            corpo = {"subtype": "success", "request_id": id_, "response": decisao}
        self._pedidos.pop(id_, None)
        await self._enviar({"type": "control_response", "response": corpo})

    async def _decidir(self, nome: str, entrada: dict[str, Any]) -> str | None:
        """None autoriza. Texto é o motivo da recusa, que volta ao Claude."""
        if nome == "Bash" and VIRAR_ROOT.search(str(entrada.get("command", ""))):
            return "Comandos de administrador não são permitidos aqui. Diga no resumo qual seria preciso."
        resumo, detalhe = descrever_acao(nome, entrada, self._pasta)
        async with self._um_card_por_vez:
            self._ctx.informar("Esperando você confirmar", None)
            # SEMPRE: o Claude lê arquivos e páginas por conta própria, então nada do que ele pede
            # pode valer por uma liberação anterior.
            autorizado = await self._ctx.confirmar(PedidoConfirmacao(Risco.SEMPRE, resumo, detalhe))
            self._ctx.informar("Claude está trabalhando", None)
        if autorizado:
            return None
        return "A pessoa não autorizou. Não tente por outro caminho; siga sem isso ou explique no resumo."


def descrever_acao(nome: str, entrada: dict[str, Any], pasta: Path) -> tuple[str, str]:
    """(resumo, detalhe) do que o Claude quer fazer. O resumo é nosso, não o texto dele."""
    if nome == "Bash" and isinstance(entrada.get("command"), str):
        comando = entrada["command"]
        extras = {k: v for k, v in entrada.items() if k not in ("command", "description")}
        detalhe = f"Pasta: {pasta}\nComando:\n{comando}"
        if extras:
            detalhe += f"\n\nOpções: {json.dumps(extras, ensure_ascii=False)}"
        return f"Claude quer executar: {_curto(comando, 80)}", detalhe

    if nome in ("Write", "Edit") and isinstance(entrada.get("file_path"), str):
        arquivo = pasta / entrada["file_path"]
        detalhe = f"Arquivo: {arquivo}\n"
        if arquivo.resolve() != arquivo:
            detalhe += f"Aponta para: {arquivo.resolve()}\n"
        if nome == "Write" and isinstance(entrada.get("content"), str):
            try:
                atual = arquivo.read_text()
            except (OSError, UnicodeDecodeError):
                atual = None
            if atual is None:
                verbo = "substituir" if arquivo.exists() else "criar"
                return f"Claude quer {verbo} {arquivo.name}", f"{detalhe}Conteúdo:\n{entrada['content']}"
            mudanca = "\n".join(difflib.unified_diff(
                atual.splitlines(), entrada["content"].splitlines(), "antes", "depois", lineterm=""
            ))
            return f"Claude quer alterar {arquivo.name}", f"{detalhe}Mudança:\n{mudanca}"
        if nome == "Edit" and {"old_string", "new_string"} <= entrada.keys():
            onde = "Trocar todas as ocorrências de" if entrada.get("replace_all") else "Trocar"
            return (
                f"Claude quer alterar {arquivo.name}",
                f"{detalhe}{onde}:\n{entrada['old_string']}\n\nPor:\n{entrada['new_string']}",
            )

    if nome == "Read" and "file_path" in entrada:
        return (
            f"Claude quer ler {_curto(Path(str(entrada['file_path'])).name, 60)}",
            f"Ler e enviar à Anthropic:\n{json.dumps(entrada, ensure_ascii=False, indent=2)}",
        )
    if nome in ("WebFetch", "WebSearch"):
        alvo = str(entrada.get("url") or entrada.get("query") or "")
        verbo = "abrir a página" if nome == "WebFetch" else "pesquisar"
        return (
            f"Claude quer {verbo}: {_curto(alvo, 80)}",
            json.dumps(entrada, ensure_ascii=False, indent=2),
        )
    return f"Claude quer usar {nome}", f"{nome}\n{json.dumps(entrada, ensure_ascii=False, indent=2)}"


def _descrever_passo(usos: list[dict[str, Any]]) -> str:
    nome, entrada = usos[-1].get("name"), usos[-1].get("input") or {}
    arquivo = Path(str(entrada.get("file_path", ""))).name
    if nome == "Read":
        quantos = len({(u.get("input") or {}).get("file_path") for u in usos if u.get("name") == "Read"})
        return f"Lendo {quantos} arquivos" if quantos > 1 else f"Lendo {arquivo}"
    if nome in ("Glob", "Grep"):
        return "Procurando nos arquivos"
    if nome in ("Write", "Edit"):
        return f"Alterando {arquivo}"
    if nome == "Bash":
        return f"Comando: {_curto(str(entrada.get('command', '')), 50)}"
    if nome == "WebSearch":
        return f"Pesquisando: {_curto(str(entrada.get('query', '')), 50)}"
    if nome == "WebFetch":
        return "Lendo uma página"
    return "Claude está trabalhando"


def _erro_conhecido(texto: str, categoria: str, fim: dict[str, Any]) -> str | None:
    baixo = texto.lower()
    if categoria in ("authentication_failed", "oauth_org_not_allowed") or "/login" in baixo:
        return (
            "O Claude Code não está conectado à sua conta. Abra um terminal, rode claude e entre com "
            "/login."
        )
    if categoria in ("rate_limit", "billing_error") or "hit your" in baixo:
        volta = re.search(r"resets\s+([^·\n]+)", texto)
        return "O limite de uso do Claude foi atingido." + (
            f" Volta em: {volta[1].strip()}." if volta else " Tente mais tarde."
        )
    if fim.get("api_error") == "connection_failed" or "unable to connect" in baixo:
        return "Não consegui falar com o Claude. Confira a internet e tente de novo."
    if categoria == "overloaded":
        return "O Claude está sobrecarregado agora. Tente daqui a pouco."
    if "no conversation found" in baixo:
        return "Essa sessão do Claude não existe mais. Comece uma nova, sem o campo continuar."
    return None


def _curto(texto: str, limite: int) -> str:
    texto = " ".join(texto.split())
    return texto if len(texto) <= limite else texto[: limite - 1] + "…"


def _marcados(marca: str) -> list[int]:
    """Processos que herdaram a marca. O Claude abre os comandos dele em sessões separadas, então
    matar só o grupo deixaria filhos vivos."""
    procurado = f"SPUTNIK_EXECUCAO={marca}".encode()
    achados = []
    for pasta in Path("/proc").iterdir():
        if pasta.name.isdigit():
            with contextlib.suppress(OSError):
                if procurado in (pasta / "environ").read_bytes().split(b"\0"):
                    achados.append(int(pasta.name))
    return achados


async def _encerrar(proc: asyncio.subprocess.Process, marca: str, espera_s: float = 4) -> None:
    """Pede para terminar, espera um pouco e força. Vale também para filhos que sobraram."""
    proc.stdin.close()
    for sinal, prazo in ((signal.SIGTERM, espera_s), (signal.SIGKILL, 2)):
        for pid in _marcados(marca):
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, sinal)
        fim = time.monotonic() + prazo
        while _marcados(marca) and time.monotonic() < fim:
            await asyncio.sleep(0.1)
    await proc.wait()
