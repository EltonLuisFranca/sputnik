"""Instalar e desinstalar numa HOME e numa raiz temporárias, sem root e sem tocar na sessão."""
import json
import os
import socket
import subprocess
import threading
from pathlib import Path

import pytest

RAIZ = Path(__file__).parents[2]
SISTEMA = RAIZ / "sistema"


@pytest.fixture
def casa(tmp_path):
    """uv, docker e systemctl de mentira: registram a chamada e nada mais."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for nome in ("uv", "docker", "systemctl", "sudo", "pkexec"):
        (bin_ / nome).write_text(f'#!/bin/sh\necho "{nome} $*" >> "{tmp_path}/chamadas"\n'
                                 + ('mkdir -p "$UV_PROJECT_ENVIRONMENT/bin"\n' if nome == "uv" else ""))
        (bin_ / nome).chmod(0o755)
    casa = tmp_path / "casa com espaço"
    (casa / ".config/hypr").mkdir(parents=True)
    (casa / ".config/hypr/hyprland.lua").write_text("-- minha config\n")
    raiz = tmp_path / "raiz"
    (raiz / "etc/polkit-1/rules.d").mkdir(parents=True)
    env = {"HOME": str(casa), "PATH": f"{bin_}:/usr/bin", "SPUTNIK_RAIZ": str(raiz), "LANG": "C.UTF-8"}

    def rodar(qual, *args, entrada=""):
        return subprocess.run([SISTEMA / qual, *args], env=env, input=entrada, capture_output=True, text=True, timeout=60)
    rodar.casa, rodar.raiz, rodar.tmp, rodar.env = casa, raiz, tmp_path, env
    return rodar


def arvore(pasta):
    return {str(p.relative_to(pasta)): p.read_bytes() if p.is_file() else None for p in pasta.rglob("*")}


def instalar(casa, *args):
    r = casa("instalar", "--sim", "--sem-modelos", "--sem-searxng", "--ollama=existente", *args)
    assert r.returncode == 0, r.stdout + r.stderr
    return r


@pytest.mark.parametrize("qual", ["instalar", "desinstalar"])
def test_simular_nao_muda_nada(casa, qual):
    if qual == "desinstalar":
        instalar(casa)
    antes = arvore(casa.casa), arvore(casa.raiz)
    r = casa(qual, "--simular")
    assert r.returncode == 0, r.stderr
    assert "nada mudou" in r.stdout
    assert (arvore(casa.casa), arvore(casa.raiz)) == antes


def test_sem_resposta_e_nao(casa):
    antes = arvore(casa.casa)
    r = casa("instalar")
    assert "Nada foi feito" in r.stdout and arvore(casa.casa) == antes


def test_instala_duas_vezes_e_remove(casa):
    instalar(casa)
    dados = casa.casa / ".local/share/sputnik"
    primeira = arvore(casa.casa)
    (casa.raiz / "etc/sputnik/modo-root").write_text("clique\n")
    (dados / "modelos").mkdir()
    (casa.casa / ".config/sputnik/config.toml").write_text("[modelo]\n")
    r = instalar(casa)
    assert "já está em dia (modo: clique)" in r.stdout  # reinstalar não muda o modo escolhido
    segunda = arvore(casa.casa)
    assert {k: v for k, v in segunda.items() if k in primeira} == primeira
    assert (dados / "programa/card/shell.qml").exists() and not (dados / "programa.velho").exists()
    assert os.access(casa.casa / ".local/bin/sputnik", os.X_OK)
    assert os.access(casa.raiz / "usr/local/lib/sputnik/executor-root", os.X_OK)
    assert (casa.casa / ".config/hypr/hyprland.lua").read_text() == "-- minha config\n"

    (casa.raiz / "etc/polkit-1/rules.d/49-sputnik.rules").touch()
    r = casa("desinstalar", "--sim")
    assert r.returncode == 0, r.stdout + r.stderr
    assert not [p for p in casa.raiz.rglob("*") if "sputnik" in p.name]
    assert not (dados / "programa").exists() and not (dados / "ambiente").exists()
    assert not list((casa.casa / ".config/systemd/user").iterdir()) and not (casa.casa / ".local/bin/sputnik").is_symlink()
    assert (dados / "modelos").exists() and (casa.casa / ".config/sputnik/config.toml").exists()
    assert casa("desinstalar", "--sim").returncode == 0  # de novo, sem nada instalado

    r = casa("desinstalar", entrada="s\ns\ns\ns\n")
    assert r.returncode == 0 and not dados.exists() and not (casa.casa / ".config/sputnik").exists()
    chamadas = (casa.tmp / "chamadas").read_text()
    assert not any(x in chamadas for x in ("systemctl", "sudo", "pkexec", "docker"))


def test_atalhos_so_com_permissao_e_com_copia(casa):
    conf = casa.casa / ".config/hypr/hyprland.lua"
    # continuar, administrador, atalhos
    r = casa("instalar", "--sem-modelos", "--sem-searxng", "--ollama=existente", entrada="s\nn\ns\n")
    assert r.returncode == 0, r.stdout + r.stderr
    assert conf.read_text().count("-- Sputnik (atalhos)") == 1 and not (casa.raiz / "usr").exists()
    [copia] = conf.parent.glob("*antes-do-sputnik*")
    assert copia.read_text() == "-- minha config\n"
    instalar(casa)
    assert conf.read_text().count("-- Sputnik (atalhos)") == 1
    assert casa("desinstalar", "--sim").returncode == 0
    assert conf.read_text().strip() == "-- minha config"


def test_comando_alheio_nao_e_substituido(casa):
    (casa.casa / ".local/bin").mkdir(parents=True)
    (casa.casa / ".local/bin/sputnik").write_text("outro")
    assert "não vou substituir" in instalar(casa).stdout
    casa("desinstalar", "--sim")
    assert (casa.casa / ".local/bin/sputnik").read_text() == "outro"


# ── comando sputnik, com um cérebro de mentira ──

@pytest.fixture
def cerebro(tmp_path):
    pasta = tmp_path / "r/sputnik"
    pasta.mkdir(parents=True)
    servidor = socket.socket(socket.AF_UNIX)
    servidor.bind(str(pasta / "cerebro.sock"))
    servidor.listen()
    recebidas = []
    estado = {"mudo": False, "tarefas": {"t1": "rodando", "t2": "pronta"}, "confirmar": True}

    def atender(c):
        with c, c.makefile("rwb") as f:
            for linha in f:
                m = json.loads(linha)
                recebidas.append(m)
                saida = []
                if m["t"] == "mudo":
                    estado["mudo"] = m["ligado"]
                elif m["t"] == "cancelar":
                    estado["tarefas"][m["id"]] = "cancelada"
                elif m["t"] == "resposta":
                    estado["confirmar"] = False
                elif m["t"] == "sincronizar":
                    saida = [{"t": "ola", "v": 1}, {"t": "onda", "b": [0.1]}, {"t": "estado", "estado": "repouso", "mudo": estado["mudo"]}]
                    saida += [{"t": "tarefa", "id": i, "titulo": i, "situacao": s} for i, s in estado["tarefas"].items()]
                    saida += [{"t": "confirmar", "id": "c1", "resumo": "x"}] if estado["confirmar"] else []
                f.write(b"".join(json.dumps(x).encode() + b"\n" for x in saida))
                f.flush()

    def aceitar():
        while True:
            try:
                c, _ = servidor.accept()
            except OSError:
                return
            threading.Thread(target=atender, args=(c,), daemon=True).start()
    threading.Thread(target=aceitar, daemon=True).start()

    def rodar(*args):
        return subprocess.run([SISTEMA / "sputnik", *args], capture_output=True, text=True, timeout=20,
                              env={"HOME": str(tmp_path), "PATH": "/usr/bin", "XDG_RUNTIME_DIR": str(tmp_path / "r")})
    rodar.recebidas, rodar.estado = recebidas, estado
    yield rodar
    servidor.close()


def test_comando_parar(cerebro):
    r = cerebro("parar")
    assert "Tudo parado" in r.stdout, r.stderr
    assert {"t": "cancelar", "id": "t1"} in cerebro.recebidas and {"t": "cancelar", "id": "t2"} not in cerebro.recebidas
    assert {"t": "resposta", "id": "c1", "ok": False} in cerebro.recebidas and cerebro.estado["mudo"]


def test_comando_falar_mudo_e_pedido(cerebro):
    assert cerebro("falar", "ligar").returncode == cerebro("falar", "desligar").returncode == 0
    assert "desligado" in cerebro("mudo").stdout and "ligado" in cerebro("mudo", "desligar").stdout
    assert cerebro("texto", "abre", "o navegador").returncode == 0
    enviadas = [m for m in cerebro.recebidas if m["t"] != "sincronizar"]
    assert enviadas == [{"t": "falar", "ligado": True}, {"t": "falar", "ligado": False}, {"t": "mudo", "ligado": True},
                        {"t": "mudo", "ligado": False}, {"t": "pedido", "texto": "abre o navegador"}]
    assert cerebro("falar").returncode and cerebro("inventado").returncode == 2


def test_comando_sem_cerebro(tmp_path):
    r = subprocess.run([SISTEMA / "sputnik", "falar", "ligar"], capture_output=True, text=True,
                       env={"HOME": str(tmp_path), "PATH": "/usr/bin", "XDG_RUNTIME_DIR": str(tmp_path)})
    assert r.returncode and "não está respondendo" in r.stderr
