import pytest


@pytest.fixture(autouse=True)
def nada_abre_de_verdade(monkeypatch):
    """Um teste que chamou a ferramenta errada já abriu quinze terminais na tela da pessoa. Só passa pelo
    lançador quem pôs um systemd-run de mentira no PATH."""
    import shutil

    from cerebro.ferramentas import acoes, sistema
    verdadeiro = acoes.lancar

    async def lancar(*args, **kwargs):
        achado = shutil.which("systemd-run") or ""
        assert "pytest" in achado, "teste tentou abrir um programa de verdade"
        await verdadeiro(*args, **kwargs)
    monkeypatch.setattr(acoes, "lancar", lancar)
    monkeypatch.setattr(sistema, "lancar", lancar)
    from cerebro.conexoes import claude_terminal
    monkeypatch.setattr(claude_terminal, "lancar", lancar)
