from __future__ import annotations

import pytest

from cerebro.conexoes.claude_avisos import Avisos
from cerebro.conexoes.claude_code import validar_pasta
from cerebro.conexoes.claude_terminal import ferramenta
from cerebro.contratos import ErroDeFerramenta, Risco
from cerebro.ferramentas.projetos import achar_projeto, procurar_projeto


@pytest.fixture
def casa(bancada):
    for p in ("Mesa/Zunido", "Mesa/Clinica/api", "Mesa/Clinica/web", "Codigo/visor", "Codigo/visor-antigo", "robo-a", "Documents/x"):
        (bancada.casa / p / ("" if p.endswith("x") else ".git")).mkdir(parents=True)
    (bancada.casa / "Mesa/Clinica/compose.yml").touch()
    return bancada.casa


@pytest.mark.parametrize("dito, pasta", [
    ("Zunido", "Mesa/Zunido"), ("o projeto da Sunido", "Mesa/Zunido"), ("/inventado/zunido", "Mesa/Zunido"), ("clínica", "Mesa/Clinica"),
    ("API da Clínica", "Mesa/Clinica/api"), ("vizor", "Codigo/visor"), ("visor antigo", "Codigo/visor-antigo"),
    ("Cloud Code", None), ("documentos", None), ("banana", None)])
def test_acha_pelo_que_foi_dito(casa, dito, pasta):
    assert procurar_projeto(dito) == (casa / pasta if pasta else None)


def test_na_duvida_pergunta(casa):
    (casa / "Codigo/robo-b/.git").mkdir(parents=True)
    with pytest.raises(ErroDeFerramenta, match="Os que existem.*Zunido"):
        achar_projeto("banana")


async def test_abre_o_claude_com_o_pedido(casa, bancada, falsos, monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    monkeypatch.setenv("TERMINAL", "kitty")
    for nome in ("systemd-run", "kitty"):
        falsos.criar(nome)
    falsos.criar("hyprctl", "exit 1")
    f = ferramenta(lambda: "/bin/claude", validar_pasta, {}, Avisos())
    pedido = {"projeto": "Sunido", "tarefa": "conserta o login; \"$HOME\" 'x'"}
    assert f.risco(pedido) == Risco.MUDA and f.risco({"projeto": "", "tarefa": ""}) == Risco.REVERSIVEL
    assert "Mesa/Zunido" in f.descrever(pedido)[1] and pedido["tarefa"] in f.descrever(pedido)[1]
    r = await f.executar(pedido, bancada.ctx())
    assert "projeto Zunido" in r.texto
    chamada = falsos.chamadas[-1] if falsos.chamadas[-1].startswith("systemd-run") else " ".join(falsos.chamadas)
    assert f"--working-directory={casa / 'Mesa/Zunido'}" in chamada and "conserta" not in chamada
    [arquivo] = (tmp_path / "run/sputnik").glob("pedido-*")
    assert arquivo.read_text() == pedido["tarefa"] and arquivo.stat().st_mode & 0o777 == 0o600
    assert "pasta pessoal" in f.descrever({"projeto": "Cloud Code", "tarefa": "/x"})[0]
    assert f.descrever({"projeto": "", "tarefa": "/x"})[1].endswith("Tarefa: /x")
    for vaga in ("executar alguma coisa", "Executar uma tarefa.", "alguma coisa", "fazer algo"):
        with pytest.raises(ErroDeFerramenta, match="o que eu peço"):
            f.descrever({"projeto": "", "tarefa": vaga})
    for clara in ("rodar os testes", "executar o build", "faz o login"):
        assert clara in f.descrever({"projeto": "", "tarefa": clara})[1]
    with pytest.raises(ErroDeFerramenta):
        f.descrever({"projeto": "banana", "tarefa": "x"})


async def test_abrir_projeto_num_programa(casa, bancada, falsos, tmp_path):
    for nome in ("systemd-run", "editor", "xdg-open"):
        falsos.criar(nome)
    falsos.criar("hyprctl", "exit 1")
    (tmp_path / "dados/applications").mkdir(parents=True)
    (tmp_path / "dados/applications/editor.desktop").write_text("[Desktop Entry]\nType=Application\nName=Editor\nExec=editor %F\n")
    await bancada.usar("abrir", {"alvo": "Sunido", "com": "editor"})
    assert falsos.chamadas[-1].endswith(f"-- editor {casa / 'Mesa/Zunido'}")
