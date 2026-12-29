from __future__ import annotations

import json
import subprocess

import pytest

from cerebro.capacidades import contar, perguntou
from cerebro.conexoes import claude_avisos
from cerebro.conexoes.claude_avisos import Avisos
from cerebro.ferramentas import criar_ferramentas
from cerebro.ferramentas.janelas import Janela


async def test_conta_uma_vez_e_depois_so_se_a_pessoa_saiu(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "com espaço"))
    frente = [Janela("0xa", "terminal", "", 0)]

    async def abertas():
        return frente
    monkeypatch.setattr(claude_avisos, "abertas", abertas)
    a = Avisos(lambda: True)
    p = a.novo("visor", "conserta")
    p.janela = "0xa"
    a.guardar(p)
    ganchos = json.loads(a.ajustes(p))["hooks"]
    vistos, esperas = [], []

    async def gancho(nome, **dados):
        comando = ganchos[nome][0]["hooks"][0]["command"]
        subprocess.run(["sh", "-c", comando], input=json.dumps(dados), text=True, check=True)
        await a.olhar(lambda p, r: vistos.append((p.projeto, p.por_voz, r)), lambda p: esperas.append(p.projeto))

    await gancho("Stop", last_assistant_message="meio", background_tasks=[{"id": 1}])
    assert vistos == []
    await gancho("Stop", last_assistant_message="Feito.")
    assert vistos == [("visor", True, "Feito.")]
    await gancho("Stop", last_assistant_message="outra")          # ela está olhando para o terminal
    await gancho("Notification")
    assert len(vistos) == 1 and esperas == []
    frente[0] = Janela("0xb", "navegador", "", 0)
    await gancho("Stop", last_assistant_message="de novo")
    await gancho("Notification")
    assert len(vistos) == 2 and esperas == ["visor"]
    assert [x.suffix for x in a.pasta.iterdir()] == [".pedido"]


@pytest.mark.parametrize("dito, e", [
    ("Me informe tudo o que você consegue fazer no geral.", True), ("Entendi. Me fale aí o que você consegue fazer.", True),
    ("O que você pode fazer?", True), ("no que você pode me ajudar?", True), ("e o que mais você sabe fazer?", True),
    ("quais são suas funções", True), ("O que você fez?", False), ("você consegue ver a página?", False),
    ("o que você consegue fazer com esse erro?", False), ("o que você pode fazer sobre o serviço parado", False)])
def test_o_que_voce_faz(dito, e):
    assert perguntou(dito) is e


def test_so_conta_o_que_esta_ligado():
    dito, lista = contar(criar_ferramentas({}))
    assert "programas" in dito and "WhatsApp" not in dito + lista and "modo ditado" in lista
