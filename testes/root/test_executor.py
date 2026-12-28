"""O executor rodando como usuário comum: segurança 5, 7 e 8 de docs/06. Com root de verdade: testes/manual.md."""
import asyncio
import json
import os
import subprocess
import time
import uuid
from pathlib import Path

import pytest

from cerebro import root_cliente as rc
from cerebro.contratos import Contexto, ErroDeFerramenta

EXECUTOR = str(Path(__file__).parents[2] / "root/executor-root")
ESTRANHOS = ["a b", "'\"", ";touch /tmp/x", "$(id)", "`id`", "linha 1\nlinha 2", "*", "~", "", "é\u202e"]


def rodar(argumentos, limite=10.0, folga=1.0, fechar_em=None, descricao=None, texto=None):
    p = subprocess.Popen([EXECUTOR, rc.descrever(argumentos) if descricao is None else descricao],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p.stdin.write(texto or json.dumps({"argumentos": argumentos, "limite": limite, "folga": folga}).encode() + b"\n")
    p.stdin.flush()
    if fechar_em is not None:
        time.sleep(fechar_em)
        p.stdin.close()
    saida, erro = p.stdout.read(), p.stderr.read()
    p.wait(20)
    return [json.loads(x) for x in saida.splitlines()], erro.decode()


def vivos(marca):
    return subprocess.run(["pgrep", "-f", marca], capture_output=True).stdout.split()


def test_argumentos_chegam_intactos():
    linhas, _ = rodar(["printf", "%s|", *ESTRANHOS])
    assert linhas[-1]["saida"] == "".join(a + "|" for a in ESTRANHOS)
    assert linhas[-1]["codigo"] == 0


def test_ambiente_pasta_e_entrada(monkeypatch):
    monkeypatch.setenv("SEGREDO_DO_AMBIENTE", "x")
    monkeypatch.setenv("PYTHONPATH", "/tmp")
    linhas, _ = rodar(["sh", "-c", "env; pwd; read x; echo leu=$?; (: </dev/tty) 2>&1 || echo sem terminal"])
    saida = linhas[-1]["saida"]
    assert "SEGREDO" not in saida and "PYTHONPATH" not in saida and "\nPATH=/usr/bin\n" in "\n" + saida
    assert "\n/\nleu=1\n" in saida and "sem terminal" in saida


def test_pasta_atual_nao_e_importada(tmp_path):
    (tmp_path / "json.py").write_text("raise SystemExit('invadido')")
    p = subprocess.run([EXECUTOR, "true"], cwd=tmp_path, input=b'{"argumentos":["true"],"limite":5,"folga":1}\n',
                       capture_output=True, env={"PYTHONPATH": str(tmp_path), "PATH": "/usr/bin"})
    assert b"invadido" not in p.stderr and b"motivo" in p.stdout


@pytest.mark.parametrize("como", ["fechar", "tempo"])
def test_encerra_filhos_ate_os_que_fogem_do_grupo(como):
    marca = f"3{uuid.uuid4().int % 10**7}"
    roteiro = (f"setsid sleep {marca} & (setsid sh -c 'trap \"\" TERM INT; sleep {marca}; sleep {marca}' &) ; "
               f"nohup sleep {marca} & sleep {marca}")
    inicio = time.monotonic()
    linhas, _ = rodar(["sh", "-c", roteiro], limite=1 if como == "tempo" else 60, fechar_em=0.6 if como == "fechar" else None)
    assert linhas[-1]["motivo"] == {"fechar": "cancelado", "tempo": "tempo"}[como]
    assert time.monotonic() - inicio < 6
    assert not vivos(marca)


def test_nada_sobra_depois_do_fim_normal():
    marca = f"3{uuid.uuid4().int % 10**7}"
    linhas, _ = rodar(["sh", "-c", f"setsid sleep {marca} & exit 3"])
    assert (linhas[-1]["motivo"], linhas[-1]["codigo"]) == ("fim", 3) and not vivos(marca)


def test_comando_tagarela_e_cortado_e_cancelavel():
    linhas, _ = rodar(["yes"], limite=60, fechar_em=0.5)
    assert linhas[-1]["motivo"] == "cancelado" and linhas[-1]["cortada"] and len(linhas[-1]["saida"]) < 33_000


def test_desistencia_antes_de_comecar(tmp_path):
    alvo = tmp_path / "x"
    pedido = json.dumps({"argumentos": ["touch", str(alvo)], "limite": 5, "folga": 1}).encode() + b"\n"
    p = subprocess.run([EXECUTOR, rc.descrever(["touch", str(alvo)])], input=pedido, capture_output=True)
    assert json.loads(p.stdout)["motivo"] == "cancelado" and not alvo.exists()


@pytest.mark.parametrize("texto", [b"", b"[]\n", b"lixo\n", b'{"argumentos":[],"limite":1,"folga":1}\n',
                                   b'{"argumentos":["true"],"limite":NaN,"folga":1}\n', b'{"argumentos":["a/b"],"limite":1,"folga":1}\n',
                                   b'{"argumentos":["true","\\u0000"],"limite":1,"folga":1}\n'])
def test_pedido_invalido(texto):
    p = subprocess.run([EXECUTOR, "true"], input=texto, capture_output=True)
    assert p.returncode and not p.stdout


def test_descricao_diferente_e_recusada():
    linhas, erro = rodar(["id"], descricao="pacman -S htop")
    assert linhas == [] and "descricao" in erro


def test_registro_sem_segredos():
    marca = uuid.uuid4().hex
    rodar(["true", marca, "--password", "S3gredo" + marca[:5], f"a\nfim motivo=falso {marca}"])
    time.sleep(0.5)
    log = subprocess.run(["journalctl", "-t", "sputnik-root", "--since", "-1min", "-o", "cat", "--no-pager"],
                         capture_output=True, text=True).stdout
    linhas = [x for x in log.splitlines() if marca in x]
    if not linhas:
        pytest.skip("journal não legível aqui")
    assert len(linhas) == 2 and "S3gredo" not in log
    assert linhas[0].startswith("inicio uid=") and linhas[1].startswith("fim motivo=fim codigo=0")


# ── o caminho inteiro pelo cliente, com o executor no lugar do pkexec ──

def contexto():
    async def confirmar(_):
        return True
    return Contexto(externo=False, confirmar=confirmar, informar=lambda *_: None)


@pytest.fixture
def ferramenta(monkeypatch):
    monkeypatch.setattr(rc, "CHAMADA", [EXECUTOR])
    monkeypatch.setattr(rc, "executor_instalado", lambda: True)
    return lambda **c: rc.criar_ferramentas_root(c)[0]


async def test_cliente_roda(ferramenta):
    r = await ferramenta().executar({"argumentos": ["printf", "%s|", *ESTRANHOS]}, contexto())
    assert r.ok and r.externo and r.texto.endswith("".join(a + "|" for a in ESTRANHOS))
    r = await ferramenta().executar({"argumentos": ["sh", "-c", "echo oi; exit 4"]}, contexto())
    assert not r.ok and "código 4" in r.texto and "oi" in r.texto
    r = await ferramenta().executar({"argumentos": ["nao-existe"]}, contexto())
    assert not r.ok and "Não chegou" in r.texto
    r = await ferramenta(limite_s=1).executar({"argumentos": ["sleep", "30"]}, contexto())
    assert not r.ok and "encerrado" in r.texto


async def test_cancelar_no_cliente_encerra_tudo(ferramenta):
    marca = f"3{uuid.uuid4().int % 10**7}"
    t = asyncio.create_task(ferramenta().executar({"argumentos": ["sh", "-c", f"setsid sleep {marca} & sleep {marca}"]}, contexto()))
    await asyncio.sleep(0.6)
    assert vivos(marca)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert not vivos(marca)


async def test_morte_do_cerebro_encerra_o_comando():
    marca = f"3{uuid.uuid4().int % 10**7}"
    pedido = json.dumps({"argumentos": ["sleep", marca], "limite": 60, "folga": 1})
    pai = subprocess.Popen(["python3", "-c", "import subprocess,sys,time\n"
                            "p=subprocess.Popen(sys.argv[1:3],stdin=-1)\np.stdin.write(sys.argv[3].encode()+b'\\n')\n"
                            "p.stdin.flush()\ntime.sleep(60)", EXECUTOR, f"sleep {marca}", pedido], stdout=subprocess.DEVNULL)
    await asyncio.sleep(1)
    assert len(vivos(marca)) >= 2
    pai.kill()
    pai.wait()
    await asyncio.sleep(1)
    assert not vivos(marca)


@pytest.mark.parametrize("roteiro,trecho", [
    ("exit 126", "fechou a janela"), ("echo 'Error: Not authorized' >&2; exit 127", "não autorizou"),
    ("echo 'No authentication agent found.' >&2; exit 127", "Nenhum programa de senha"), ("exit 127", "127"),
    ("echo 'a descricao nao corresponde' >&2; exit 1", "outra versão"),
])
async def test_recusas_do_pkexec(ferramenta, monkeypatch, roteiro, trecho):
    monkeypatch.setattr(rc, "CHAMADA", ["/bin/sh", "-c", roteiro])
    with pytest.raises(ErroDeFerramenta, match=trecho):
        await ferramenta().executar({"argumentos": ["true"]}, contexto())


async def test_senha_que_ninguem_digita(ferramenta, monkeypatch):
    monkeypatch.setattr(rc, "CHAMADA", ["/bin/sh", "-c", "exec sleep 60"])
    with pytest.raises(ErroDeFerramenta, match="a tempo"):
        await ferramenta(limite_senha_s=0.3).executar({"argumentos": ["true"]}, contexto())


async def test_sem_executor(monkeypatch):
    monkeypatch.setattr(rc, "EXECUTOR", "/nao/existe")
    with pytest.raises(ErroDeFerramenta, match="sistema/instalar"):
        await rc.criar_ferramentas_root({})[0].executar({"argumentos": ["true"]}, contexto())
    monkeypatch.setattr(rc, "EXECUTOR", EXECUTOR)  # do usuário comum: não serve
    assert not rc.executor_instalado()
