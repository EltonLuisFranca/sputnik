"""O módulo da Waybar: o que aparece em cada situação, e a saída quando a barra fecha."""
import asyncio
import json
import os
import subprocess
import time
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest

from cerebro.nucleo.servidor import Servidor

ARQUIVO = Path(__file__).parent.parent / "sistema/barra-waybar"


@pytest.fixture(scope="module")
def modulo():
    carregador = SourceFileLoader("barra_waybar", str(ARQUIVO))
    m = module_from_spec(spec_from_loader("barra_waybar", carregador))
    carregador.exec_module(m)
    return m


@pytest.fixture
def barra(modulo):
    b = modulo.Barra()
    b.ligado = True
    return b


def test_situacoes_e_botao_de_parar(barra):
    def ver(**m):
        barra.receber(m)
        return barra.desenhar(1000.05)["class"], barra.botao(0)["text"]
    assert ver(t="estado", estado="repouso", mudo=False) == ("repouso", "")
    assert ver(t="estado", estado="repouso", mudo=False, janela=True) == ("janela", "")
    assert ver(t="estado", estado="pensando", mudo=False) == ("pensando", "■")
    assert ver(t="tarefa", id="t1", titulo="<b>Procurar", situacao="rodando")[1] == "■"
    assert ver(t="estado", estado="trabalhando", mudo=True) == ("trabalhando", "■")
    assert "&lt;b&gt;Procurar" in barra.desenhar(0)["tooltip"]
    assert ver(t="tarefa", id="t1", titulo="x", situacao="cancelada")[1] == ""
    assert ver(t="estado", estado="repouso", mudo=True) == ("mudo", "")
    assert ver(t="fala", ligado=True) == ("falando", "■")
    assert ver(t="ola") == ("repouso", "")
    barra.ligado = False
    assert ver(t="estado", estado="pensando") == ("desligado", "")


def test_ao_piscar_avisa_o_css(barra):
    aberto, fechado = barra.desenhar(0.15), barra.desenhar(0.05)
    assert (aberto["class"], fechado["class"]) == ("repouso", ["repouso", "piscando"])
    assert aberto["text"] != fechado["text"]


def test_onda_e_relogio(modulo, barra):
    assert modulo.onda([]) == "▁▁▁▁▁" and modulo.onda([1, 1, 0.5, 0.5, 0, 0]) == "▁▅█▅▁"
    assert modulo.onda([9, -1, float(0)]) == "▁▁█▁▁"
    barra.receber({"t": "relogio", "id": "k1", "situacao": "rodando", "inicio": 100, "duracao": None})
    assert barra.desenhar(165.5)["text"].endswith(" 01:05")
    barra.receber({"t": "relogio", "id": "k2", "situacao": "rodando", "inicio": 100, "duracao": 4000})
    assert barra.desenhar(100.5)["text"].endswith(" 1:06:40")
    barra.receber({"t": "relogio", "id": "k2", "situacao": "removido"})
    barra.receber({"t": "relogio", "id": "k1", "situacao": "pausado", "inicio": 100, "decorrido": 7})
    assert barra.desenhar(900)["text"].endswith(" 00:07")


def test_sem_cerebro_mostra_desligado_e_sai_quando_a_barra_fecha(tmp_path):
    p = subprocess.Popen([ARQUIVO, "estado"], stdout=subprocess.PIPE, env={**os.environ, "XDG_RUNTIME_DIR": str(tmp_path)})
    assert json.loads(p.stdout.readline())["class"] == "desligado"
    p.stdout.close()
    p.wait(5)


@pytest.mark.parametrize("comando", [["barra-waybar", "parar"], ["sputnik", "falar", "ligar"], ["sputnik", "texto", "oi"]])
async def test_ordem_de_quem_manda_e_sai_sempre_chega(tmp_path, comando):
    """Fechar logo depois de mandar perdia uma ordem em cada mil, com o cérebro trabalhando. É raro demais para
    provocar aqui: este teste só garante que a ordem chega e que o comando não fica preso esperando."""
    chegaram = []

    def cumprimentar(cliente):
        cliente.enviar({"t": "ola", "v": 1})
        time.sleep(0.1)         # ocupado: dá tempo de quem manda fechar
    s = Servidor(tmp_path / "sputnik", lambda m, c: chegaram.append(m["t"]), cumprimentar)
    await s.iniciar()
    for _ in range(3):
        p = await asyncio.create_subprocess_exec(ARQUIVO.parent / comando[0], *comando[1:],
                                                 env={**os.environ, "XDG_RUNTIME_DIR": str(tmp_path)})
        assert await asyncio.wait_for(p.wait(), 5) == 0
    await s.encerrar()
    assert len(chegaram) == 3


def test_musica(modulo):
    assert modulo.musica("")["class"] == modulo.musica("Stopped|x")["class"] == "stopped"
    m = modulo.musica("Playing|Tom & Jerry | ao vivo — <b>")
    assert (m["class"], m["tooltip"]) == ("playing", "Tom &amp; Jerry | ao vivo — &lt;b&gt;")
    assert modulo.musica("Paused|x — y")["class"] == "paused"
    for modo, texto in (("tocando", m["text"]), ("nome", "Tom &amp; Jerry | ao vivo")):
        assert modulo.musica("Playing|Tom & Jerry | ao vivo — <b>", modo)["text"] == texto
        assert modulo.musica("Paused|x — y", modo)["text"] == ""        # a Waybar esconde o módulo


def test_musica_encerra_o_playerctl_com_a_barra(tmp_path):
    falso = tmp_path / "playerctl"
    falso.write_text("#!/bin/sh\necho $$ > %s/pid\necho 'Playing|a — b'\nexec sleep 60\n" % tmp_path)
    falso.chmod(0o755)
    p = subprocess.Popen([str(ARQUIVO), "musica"], stdout=subprocess.PIPE, env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
    assert [json.loads(p.stdout.readline())["class"] for _ in range(2)] == ["stopped", "playing"]
    p.stdout.close()
    assert p.wait(3) == 0
    with pytest.raises(ProcessLookupError):
        os.kill(int((tmp_path / "pid").read_text()), 0)


@pytest.mark.parametrize("args, chamada", [(["abrir"], "barra custom-sputnik"), (["abrir", "clock"], "barra clock"), (["medida", "512"], "medida 512")])
def test_chama_o_card(tmp_path, args, chamada):
    falso = tmp_path / "qs"
    falso.write_text('#!/bin/sh\necho "$@"\n')
    falso.chmod(0o755)
    r = subprocess.run([str(ARQUIVO), *args], capture_output=True, text=True, env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
    assert r.returncode == 0 and r.stdout.strip().endswith("ipc call sputnik " + chamada)


def test_ligar_e_desligar_nao_mexem_no_card_alem_de_abrir(tmp_path):
    """O card abre as outras páginas da barra: desligar o assistente não pode levá-lo junto."""
    falso = tmp_path / "systemctl"
    falso.write_text('#!/bin/sh\necho "$@" >> %s/chamadas\n' % tmp_path)
    falso.chmod(0o755)
    for comando in ("desligar", "ligar"):
        r = subprocess.run([ARQUIVO.parent / "sputnik", comando], env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
        assert r.returncode == 0
    parar, _, iniciar = (tmp_path / "chamadas").read_text().splitlines()
    assert parar == "--user stop sputnik-cerebro.service sputnik-ollama.service"
    assert iniciar == "--user start sputnik-cerebro.service sputnik-card.service"
