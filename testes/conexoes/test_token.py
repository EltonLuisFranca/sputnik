import os
import pty
import subprocess
import sys
import time

from servidor_falso import TOKEN, Falso

COMANDO = [sys.executable, "-m", "cerebro.conexoes.token"]


def test_guardar_nao_mostra_e_testar_conecta(tmp_path):
    mestre, escravo = pty.openpty()
    p = subprocess.Popen([*COMANDO, "guardar", "loja"], stdin=escravo, stdout=escravo, stderr=escravo,
                         start_new_session=True, preexec_fn=lambda: os.open(os.ttyname(0), os.O_RDWR))
    os.close(escravo)
    tela = os.read(mestre, 1000)
    time.sleep(0.2)
    os.write(mestre, TOKEN.encode() + b"\n")
    assert p.wait(10) == 0
    try:
        while pedaco := os.read(mestre, 1000):
            tela += pedaco
    except OSError:
        pass
    os.close(mestre)
    assert "não aparece" in tela.decode() and "Guardada" in tela.decode()
    assert TOKEN not in tela.decode()
    assert (tmp_path / "cofre/loja").read_text() == TOKEN
    assert TOKEN not in (tmp_path / "registro.jsonl").read_text()

    falso = Falso()
    config = tmp_path / "config/sputnik/config.toml"
    config.parent.mkdir(parents=True)
    config.write_text(f'[mcp.loja]\nurl = "{falso.url}"\n')
    r = subprocess.run([*COMANDO, "testar", "loja"], capture_output=True, text=True)
    falso.fechar()
    assert r.returncode == 0 and "45 ações" in r.stdout, r.stderr

    assert subprocess.run([*COMANDO, "remover", "loja"], capture_output=True).returncode == 0
    assert not (tmp_path / "cofre/loja").exists()


def test_recusa_chave_por_argumento_ou_canal():
    assert subprocess.run([*COMANDO, "guardar", "loja", "x"], capture_output=True).returncode == 2
    assert subprocess.run([*COMANDO, "guardar", "loja"], input=b"x", capture_output=True).returncode == 2
