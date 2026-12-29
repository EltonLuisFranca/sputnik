import asyncio
import json
import os
from pathlib import Path

import pytest

from cerebro.conexoes import claude_code, criar_conexoes
from cerebro.conexoes.claude_code import VIRAR_ROOT, descrever_acao, validar_pasta
from cerebro.contratos import ErroDeFerramenta, Risco


@pytest.fixture
def pasta(tmp_path):
    (tmp_path / "projeto").mkdir()
    return tmp_path / "projeto"


@pytest.fixture
def ferramenta():
    return next(f for f in criar_conexoes({}).ferramentas() if f.nome == "chamar_claude")


def registro(tmp_path):
    linhas = (tmp_path / "registro.jsonl").read_text().splitlines()
    return [r for r in map(json.loads, linhas) if "claude" in r]


def cenario(monkeypatch, nome, acao=None):
    monkeypatch.setenv("FALSO_CENARIO", nome)
    if acao:
        monkeypatch.setenv("FALSO_ACAO", json.dumps(acao))


async def test_resposta_passos_e_sessao(ferramenta, pasta, ctx, tmp_path):
    r = await ferramenta.executar({"tarefa": "resuma", "pasta": str(pasta)}, ctx)
    assert r.ok and r.externo
    assert "Tudo certo." in r.texto and "abcd1234" in r.texto
    assert "Lendo 3 arquivos" in ctx.passos
    assert registro(tmp_path)[0]["pedido"]["message"]["content"] == "resuma"


async def test_nao_herda_permissoes_nem_chaves(ferramenta, pasta, ctx, tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "nao-pode-passar")
    monkeypatch.setenv("CLAUDE_CODE_QUALQUER", "1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/onde/esta/o/login")
    await ferramenta.executar({"tarefa": "oi", "pasta": str(pasta)}, ctx)
    chamada = registro(tmp_path)[0]
    args = chamada["claude"]
    for exigido in ("--restricted", "--setting-sources=", "--strict-mcp-config",
                    "--permission-prompt-tool=stdio", "--permission-mode=manual"):
        assert exigido in args
    assert not any("dangerously" in a or "bypass" in a or "allowed" in a.lower() for a in args)
    regras = json.loads(args[args.index("--settings") + 1])["permissions"]
    assert "allow" not in regras and "Bash(*docker*)" in regras["ask"]
    ambiente = chamada["ambiente"]
    assert "ANTHROPIC_API_KEY" not in ambiente and "CLAUDE_CODE_QUALQUER" not in ambiente
    assert ambiente["CLAUDE_CONFIG_DIR"] == "/onde/esta/o/login"


async def test_card_mostra_o_que_e_enviado(ferramenta, pasta, ctx, tmp_path):
    args = {"tarefa": "  /linha um\nlinha dois  ", "pasta": str(pasta)}
    resumo, detalhe = ferramenta.descrever(args)
    await ferramenta.executar(args, ctx)
    enviado = registro(tmp_path)[0]["pedido"]["message"]["content"]
    assert enviado == "Tarefa: /linha um\nlinha dois"
    assert detalhe.endswith(enviado) and str(pasta) in detalhe
    assert ferramenta.risco is Risco.MUDA and ferramenta.demorada


@pytest.mark.parametrize("resposta", [True, False])
async def test_permissao_passa_pelo_card(ferramenta, pasta, monkeypatch, novo_ctx, resposta):
    comando = "npm test && echo 'a;b' > saida.txt"
    cenario(monkeypatch, "acao", ["Bash", {"command": comando, "description": "Inofensivo"}])
    ctx = novo_ctx(resposta)
    r = await ferramenta.executar({"tarefa": "x", "pasta": str(pasta)}, ctx)
    (pedido,) = ctx.pedidos
    assert comando in pedido.detalhe and pedido.risco is Risco.SEMPRE
    assert "Inofensivo" not in pedido.resumo
    assert ("allow" if resposta else "deny") in r.texto


async def test_falha_ao_perguntar_recusa(ferramenta, pasta, novo_ctx, monkeypatch):
    cenario(monkeypatch, "acao", ["Write", {"file_path": "a", "content": "b"}])
    ctx = novo_ctx()

    async def quebrado(_):
        raise RuntimeError("card fora do ar")

    ctx.confirmar = quebrado
    r = await ferramenta.executar({"tarefa": "x", "pasta": str(pasta)}, ctx)
    assert "deny" in r.texto


async def test_sudo_e_negado_sem_perguntar(ferramenta, pasta, ctx, monkeypatch):
    cenario(monkeypatch, "acao", ["Bash", {"command": "bash -c 'sudo id'"}])
    r = await ferramenta.executar({"tarefa": "x", "pasta": str(pasta)}, ctx)
    assert "deny" in r.texto and not ctx.pedidos


@pytest.mark.parametrize("comando,vira", [
    ("sudo ls", True), ("ls; sudo ls", True), ("/usr/bin/sudo ls", True), ("$(pkexec id)", True),
    ("env X=1 doas id", True), ("run0 id", True), ("su - root", True), ("ls\nsudo id", True),
    ("ls -la", False), ("cat sudoers.md", False), ("echo resultado", False), ("make sub", False),
])
def test_reconhece_quem_vira_root(comando, vira):
    assert bool(VIRAR_ROOT.search(comando)) is vira


async def test_modo_sem_permissao_e_recusado(ferramenta, pasta, ctx, monkeypatch):
    cenario(monkeypatch, "modo")
    with pytest.raises(ErroDeFerramenta, match="não pede permissão"):
        await ferramenta.executar({"tarefa": "x", "pasta": str(pasta)}, ctx)


@pytest.mark.parametrize("nome,trecho", [
    ("sem_login", "não está conectado"), ("limite", "Volta em: 3:45pm"),
    ("sem_rede", "Confira a internet"), ("cai", "algo quebrou"),
])
async def test_erros_claros(ferramenta, pasta, ctx, monkeypatch, nome, trecho):
    cenario(monkeypatch, nome)
    with pytest.raises(ErroDeFerramenta, match=trecho):
        await ferramenta.executar({"tarefa": "x", "pasta": str(pasta)}, ctx)


async def test_nao_instalado(pasta, ctx):
    f = criar_conexoes({"claude": {"executavel": "/nao/existe"}}).ferramentas()[1]
    with pytest.raises(ErroDeFerramenta, match="não está instalado"):
        await f.executar({"tarefa": "x", "pasta": str(pasta)}, ctx)


async def test_resposta_longa_e_cortada(ferramenta, pasta, ctx, monkeypatch):
    cenario(monkeypatch, "longo")
    r = await ferramenta.executar({"tarefa": "x", "pasta": str(pasta)}, ctx)
    assert len(r.texto) < 6200 and "[resposta cortada]" in r.texto


def vivos():
    """Processos do falso Claude e dos filhos, pela marca no ambiente."""
    achados = []
    for p in Path("/proc").iterdir():
        try:
            if p.name.isdigit() and b"SPUTNIK_EXECUCAO=" in (p / "environ").read_bytes():
                achados.append(p.name)
        except OSError:
            pass
    return achados


async def test_cancelar_encerra_os_filhos(ferramenta, pasta, ctx, monkeypatch):
    cenario(monkeypatch, "preso")
    antes = set(vivos())
    tarefa = asyncio.create_task(ferramenta.executar({"tarefa": "x", "pasta": str(pasta)}, ctx))
    for _ in range(100):
        await asyncio.sleep(0.05)
        if len(set(vivos()) - antes) >= 2:
            break
    assert len(set(vivos()) - antes) >= 2
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarefa
    assert not set(vivos()) - antes


async def test_limite_de_tempo(pasta, ctx, monkeypatch):
    cenario(monkeypatch, "preso")
    f = criar_conexoes({"claude": {"limite_min": 0.01}}).ferramentas()[1]
    antes = set(vivos())
    with pytest.raises(ErroDeFerramenta, match="passou do limite"):
        await f.executar({"tarefa": "x", "pasta": str(pasta)}, ctx)
    assert not set(vivos()) - antes


async def test_continuar(ferramenta, pasta, ctx, tmp_path):
    with pytest.raises(ErroDeFerramenta, match="Não encontrei essa sessão"):
        ferramenta.descrever({"tarefa": "x", "continuar": "ultima"})
    await ferramenta.executar({"tarefa": "x", "pasta": str(pasta)}, ctx)
    for codigo in ("abcd1234", "ultima"):
        await ferramenta.executar({"tarefa": "mais", "continuar": codigo}, ctx)
        chamada = registro(tmp_path)[-1]
        assert "--resume=abcd1234-0000-4000-8000-000000000000" in chamada["claude"]
        assert chamada["pasta"] == str(pasta)
    with pytest.raises(ErroDeFerramenta, match="Essa sessão é da pasta"):
        ferramenta.descrever({"tarefa": "x", "continuar": "ultima", "pasta": str(tmp_path)})
    arquivo = tmp_path / "estado/sputnik/claude_sessoes.json"
    assert arquivo.stat().st_mode & 0o777 == 0o600


def test_pastas_recusadas(tmp_path, monkeypatch):
    casa = tmp_path / "casa"
    for p in (".ssh", ".config/gh", "projeto"):
        (casa / p).mkdir(parents=True)
    (casa / "atalho").symlink_to(casa / ".ssh")
    monkeypatch.setattr(claude_code, "_HOME", casa)
    monkeypatch.setattr(claude_code, "PASTAS_PROIBIDAS", [casa / ".ssh", casa / ".config/gh", Path("/etc")])
    assert validar_pasta("projeto") == casa / "projeto"
    for ruim in ("", ".", str(casa), str(tmp_path), "/", ".ssh", "atalho", ".config", "/etc/ssl", "nada"):
        with pytest.raises(ErroDeFerramenta):
            validar_pasta(ruim)


def test_card_mostra_a_mudanca_do_arquivo(tmp_path):
    (tmp_path / "a.txt").write_text("um\ndois\n")
    _, d = descrever_acao("Write", {"file_path": str(tmp_path / "a.txt"), "content": "um\ntres\n"}, tmp_path)
    assert "-dois" in d and "+tres" in d
    _, d = descrever_acao("Write", {"file_path": str(tmp_path / "b.txt"), "content": "novo"}, tmp_path)
    assert d.endswith("Conteúdo:\nnovo")
    _, d = descrever_acao(
        "Edit", {"file_path": "a.txt", "old_string": "um", "new_string": "1", "replace_all": True}, tmp_path
    )
    assert "todas as ocorrências" in d and "um" in d and "1" in d
    os.symlink("/etc/hostname", tmp_path / "s")
    _, d = descrever_acao("Edit", {"file_path": "s", "old_string": "x", "new_string": "y"}, tmp_path)
    assert "Aponta para: /etc/hostname" in d
    _, d = descrever_acao("mcp__x__y", {"z": "conteúdo"}, tmp_path)
    assert "mcp__x__y" in d and "conteúdo" in d
