"""Navegador de verdade, sem janela, em páginas servidas aqui mesmo."""

from __future__ import annotations

import asyncio
import shutil

import pytest

from cerebro.contratos import Contexto, ErroDeFerramenta, Risco
from cerebro.navegador import navegador as modulo
from cerebro.navegador.navegador import Navegador

precisa = pytest.mark.skipif(not any(shutil.which(p) for p in modulo._PROGRAMAS), reason="sem Chrome")

INICIO = """<title>Loja</title><h1>Bem-vindo</h1><p>Frete grátis hoje</p>
<form action=/busca><input name=q placeholder="Pesquisar"><button>Buscar</button></form>
<a href=/produto>Teclado azul</a><a href=/novo target=_blank>Outra aba</a><button style="display:none">Oculto</button>
<select aria-label=Cor><option>Azul<option>Verde água</select><a href="http://192.168.0.1/">Roteador</a>
<button onclick="document.title='comprado'">Comprar agora</button><button onclick="document.title='menu'">Menu</button>
<div style="height:3000px"></div><p>Rodapé</p>"""
CONTATO = """<title>Contato</title><form method=post action=/enviar><label>Nome <input name=nome></label>
<label>Senha <input type=password name=s></label><textarea name=msg placeholder=Mensagem></textarea><button>Mandar</button></form>"""


@pytest.fixture
async def site():
    pedidos = []

    async def atender(leitor, escritor):
        linha = (await leitor.readline()).decode().split()
        while (await leitor.readline()).strip():
            pass
        pedidos.append(" ".join(linha[:2]))
        corpo = {"/": INICIO, "/contato": CONTATO}.get(linha[1], f"<title>{linha[1]}</title>ok").encode()
        escritor.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % len(corpo) + corpo)
        await escritor.drain()
        escritor.close()
    servidor = await asyncio.start_server(atender, "127.0.0.1", 0)
    async with servidor:
        yield f"http://127.0.0.1:{servidor.sockets[0].getsockname()[1]}", pedidos
        servidor.close_clients()        # o Chrome deixa conexões abertas de reserva


@pytest.fixture
async def nav(tmp_path, monkeypatch):
    async def nenhuma():
        return None
    monkeypatch.setattr(modulo, "abertas", nenhuma)
    n = Navegador({"argumentos": ["--headless=new"]}, {}, tmp_path / "perfil")
    n.pedidos, n.resposta = [], True

    async def confirmar(p):
        n.pedidos.append(p)
        return n.resposta
    ctx = Contexto(False, confirmar, lambda *_: None)

    async def usar(acao, item=None, **args):
        if item:
            args["numero"] = next(i for i, d in enumerate(n._visto["itens"], 1) if d["nome"] == item)
        return (await n.ferramentas()[0].executar({"contar": "x", "acao": acao, **args}, ctx)).texto
    n.usar = usar
    yield n
    await n.encerrar()


@precisa
async def test_navega_e_pede_licenca_so_no_que_importa(nav, site):
    url, pedidos = site
    t = await nav.usar("abrir", endereco=url + "/")
    assert 'campo "Pesquisar"' in t and 'link "Teclado azul"' in t and "Frete grátis" in t and "Oculto" not in t and "rolar_baixo" in t
    assert "Rodapé" not in t and "Rodapé" in await nav.usar("ler")
    assert '"Verde água"' in await nav.usar("escrever", "Cor", texto="verde agua")
    await nav.usar("clicar", "Menu")
    assert "Página: menu" in (await nav.usar("rolar_cima")) and nav.pedidos == []
    nav.resposta = False
    for perigoso in ("Comprar agora", "Roteador"):
        with pytest.raises(ErroDeFerramenta, match="não autorizou"):
            await nav.usar("clicar", perigoso)
    assert [p.risco for p in nav.pedidos] == [Risco.SEMPRE] * 2 and nav._visto["titulo"] == "menu"
    await nav.usar("escrever", "Pesquisar", texto="teclado sem fio", enter=True)
    assert "GET /busca?q=teclado+sem+fio" in pedidos and len(nav.pedidos) == 2
    assert "/busca" not in await nav.usar("voltar")
    assert "Página: /novo" in await nav.usar("clicar", "Outra aba")


@precisa
async def test_formulario_e_senha(nav, site):
    url, pedidos = site
    assert "pede senha" in await nav.usar("abrir", endereco=url + "/contato")
    with pytest.raises(ErroDeFerramenta, match="quem digita é a pessoa"):
        await nav.usar("escrever", "Senha", texto="123")
    await nav.usar("escrever", "Nome", texto="Ana")
    nav.resposta = False
    with pytest.raises(ErroDeFerramenta, match="não autorizou"):
        await nav.usar("clicar", "Mandar")
    assert "Nome: Ana" in nav.pedidos[0].detalhe and not any("/enviar" in p for p in pedidos)
    nav.resposta = True
    await nav.usar("clicar", "Mandar")
    assert "POST /enviar" in pedidos
    with pytest.raises(ErroDeFerramenta, match="argumento numero"):
        await nav.usar("clicar", numero=99)


@pytest.mark.parametrize("dito, url", [
    ("YouTube", "https://www.youtube.com/"), ("o site do Mercado Livre", "https://www.mercadolivre.com.br/"),
    ("exemplo.com.br/a", "https://exemplo.com.br/a"), ("preço de teclado", "https://duckduckgo.com/?q=pre%C3%A7o+de+teclado")])
def test_destino(dito, url):
    assert Navegador.destino(dito) == url


def test_destino_recusa_outros_esquemas():
    for ruim in ("file:///etc/passwd", "javascript:alert(1)", "https://a:b@c.com/"):
        with pytest.raises(ErroDeFerramenta):
            Navegador.destino(ruim)
