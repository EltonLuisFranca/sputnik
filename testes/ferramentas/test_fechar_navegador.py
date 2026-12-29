"""Pedido de fechar a janela do Sputnik já fechou a da pessoa, com todas as abas."""

import pytest

from cerebro.contratos import Contexto, ErroDeFerramenta
from cerebro.ferramentas import janelas


@pytest.mark.parametrize("alvo", ["navegador", "o navegador", "sua janela do navegador", "seu navegador"])
async def test_com_dois_navegadores_nao_adivinha_qual_fechar(monkeypatch, alvo):
    async def abertas():
        return [janelas.Janela("0x1", "zen", "Minhas abas", 0)]

    async def mandar(*_):
        raise AssertionError("fechou a janela da pessoa")
    monkeypatch.setattr(janelas, "abertas", abertas)
    monkeypatch.setattr(janelas, "_mandar", mandar)
    monkeypatch.setattr(janelas, "navegador_proprio", lambda: True)
    with pytest.raises(ErroDeFerramenta, match="Nada foi fechado"):
        await janelas._janela({"acao": "fechar", "alvo": alvo}, Contexto(False, None, lambda *_: None), {})
