import asyncio
import gzip
import ipaddress
import json
import socket
import ssl
import subprocess
import zlib

import httpcore
import pytest

from cerebro.contratos import ErroDeFerramenta
from cerebro.ferramentas import internet, rede
from cerebro.ferramentas.processos import Saida

PUBLICO = "93.184.216.34"


class Internet:
    """Nomes e IPs de mentira. A conexão com qualquer IP público cai no servidor local."""

    def __init__(self):
        self.nomes = {"publico.teste": [[PUBLICO]]}
        self.conexoes, self.consultas, self.pedidos = [], [], []
        self.paginas = {}
        self.porta = 0

    async def resolver(self, nome, porta):
        self.consultas.append(nome)
        respostas = self.nomes.get(nome)
        if respostas is None:       # IP escrito direto, em qualquer formato
            return await rede._resolver(nome, porta)
        return respostas.pop(0) if len(respostas) > 1 else respostas[0]

    async def conectar(self, ip, porta, **opcoes):
        self.conexoes.append(ip)
        return await httpcore.AnyIOBackend().connect_tcp("127.0.0.1", self.porta, **opcoes)

    async def atender(self, leitor, escritor):
        try:
            linhas = (await leitor.readuntil(b"\r\n\r\n")).decode().split("\r\n")
            self.pedidos.append(linhas)
            resposta = self.paginas[linhas[0].split()[1]]
            if callable(resposta):
                await resposta(escritor)
            else:
                escritor.write(resposta)
                await escritor.drain()
        except (ConnectionError, asyncio.IncompleteReadError, KeyError, ssl.SSLError):
            pass
        finally:
            escritor.close()

    def baixar(self, url, **extra):
        return rede.baixar(url, resolvedor=self.resolver, conector=self.conectar, **extra)


def resposta(corpo=b"", situacao="200 OK", **campos):
    campos = {"Content-Type": "text/html; charset=utf-8", "Content-Length": len(corpo)} | {
        k.replace("_", "-"): v for k, v in campos.items()}
    return (f"HTTP/1.1 {situacao}\r\n" + "".join(f"{k}: {v}\r\n" for k, v in campos.items())
            + "\r\n").encode() + corpo


def desvio(para):
    return resposta(situacao="302 Found", Location=para)


@pytest.fixture
async def rede_falsa():
    falsa = Internet()
    servidor = await asyncio.start_server(falsa.atender, "127.0.0.1", 0)
    falsa.porta = servidor.sockets[0].getsockname()[1]
    yield falsa
    servidor.close()


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "127.9.9.9", "0.0.0.0", "10.0.0.1", "172.16.0.1", "192.168.0.1", "169.254.169.254",
    "100.64.0.1", "224.0.0.1", "239.1.1.1", "240.0.0.1", "255.255.255.255", "192.0.2.1", "198.18.0.1",
    "::", "::1", "::ffff:127.0.0.1", "::ffff:192.168.0.1", "::ffff:93.184.216.34", "::127.0.0.1",
    "fe80::1", "fe80::1%lo", "fc00::1", "fd12::1", "fec0::1", "ff02::1", "64:ff9b::7f00:1", "2002:7f00:1::1",
    "2001::1",
])
def test_ip_recusado(ip):
    assert not rede.ip_publico(ipaddress.ip_address(ip))


def test_ip_publico_e_vizinho_com_ipv6_publico():
    ip = ipaddress.ip_address("2606:4700::1111")
    assert rede.ip_publico(ip) and rede.ip_publico(ipaddress.ip_address(PUBLICO))
    assert not rede.ip_publico(ip, [ipaddress.ip_network("2606:4700::/64")])


@pytest.mark.parametrize("url", [
    "http://127.0.0.1/", "http://127.0.0.1:11434/api/tags", "http://192.168.0.1/", "http://[::1]/",
    "http://[::ffff:127.0.0.1]/", "http://2130706433/", "http://0x7f.1/", "http://0177.0.0.1/",
    "http://127.1/", "http://localhost/", "http://169.254.169.254/latest", "http://100.100.100.100/",
])
async def test_recusa_endereco_local(rede_falsa, url):
    with pytest.raises(ErroDeFerramenta, match="Recusado|Não encontrei"):
        await rede_falsa.baixar(url)
    assert rede_falsa.conexoes == []


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://publico.teste/", "javascript:alert(1)", "gopher://x/", "//publico.teste/",
    "publico.teste", "http://", "http://usuario:senha@publico.teste/", "http://publico.teste:porta/",
])
async def test_recusa_outros_esquemas(rede_falsa, url):
    with pytest.raises(ErroDeFerramenta):
        await rede_falsa.baixar(url)
    assert rede_falsa.consultas == []


@pytest.mark.parametrize("destino", [
    "http://127.0.0.1/x", "http://192.168.0.1/", "http://interno.teste/", "http://[::ffff:10.0.0.1]/",
    "//127.0.0.1/", "file:///etc/passwd",
])
async def test_recusa_redirecionamento_para_dentro(rede_falsa, destino):
    rede_falsa.nomes["interno.teste"] = [["10.1.2.3"]]
    rede_falsa.paginas["/"] = desvio(destino)
    with pytest.raises(ErroDeFerramenta, match="Recusado|Só leio"):
        await rede_falsa.baixar("http://publico.teste/")
    assert rede_falsa.conexoes == [PUBLICO]


async def test_troca_de_dns(rede_falsa):
    """O nome muda para um IP local depois da conferência: a conexão usa o IP conferido, e o
    pedido seguinte é conferido de novo."""
    rede_falsa.nomes["muda.teste"] = [[PUBLICO], ["127.0.0.1"]]
    rede_falsa.paginas |= {"/": resposta(b"ok"), "/a": desvio("/")}
    assert (await rede_falsa.baixar("http://muda.teste/")).corpo == b"ok"
    assert rede_falsa.consultas == ["muda.teste"] and rede_falsa.conexoes == [PUBLICO]

    rede_falsa.nomes["muda.teste"] = [[PUBLICO], ["127.0.0.1"]]
    with pytest.raises(ErroDeFerramenta, match="Recusado"):
        await rede_falsa.baixar("http://muda.teste/a")
    assert rede_falsa.conexoes == [PUBLICO, PUBLICO]


async def test_um_ip_local_entre_publicos_recusa(rede_falsa):
    rede_falsa.nomes["misto.teste"] = [[PUBLICO, "192.168.0.10"]]
    with pytest.raises(ErroDeFerramenta, match="Recusado"):
        await rede_falsa.baixar("http://misto.teste/")
    assert rede_falsa.conexoes == []


async def test_limite_de_redirecionamentos(rede_falsa):
    rede_falsa.paginas |= {f"/{n}": desvio(f"/{n + 1}") for n in range(9)} | {"/5": resposta(b"fim")}
    assert (await rede_falsa.baixar("http://publico.teste/0")).corpo == b"fim"
    rede_falsa.paginas["/5"] = desvio("/6")
    with pytest.raises(ErroDeFerramenta, match="mais de 5"):
        await rede_falsa.baixar("http://publico.teste/0")


async def test_tamanho_e_bomba_de_zip(rede_falsa):
    zeros = zlib.compressobj(9, wbits=31)
    bomba = b"".join(zeros.compress(bytes(1024 * 1024)) for _ in range(200)) + zeros.flush()
    assert len(bomba) < rede.LIMITE_BYTES
    rede_falsa.paginas |= {
        "/grande": resposta(b"a" * (rede.LIMITE_BYTES + 10)),
        "/exata": resposta(b"a" * rede.LIMITE_BYTES),
        "/bomba": resposta(bomba, Content_Encoding="gzip"),
        "/zip": resposta(gzip.compress(b"texto"), Content_Encoding="gzip"),
        "/br": resposta(b"x", Content_Encoding="br"),
    }
    for caminho, cortada in (("/grande", True), ("/exata", False), ("/bomba", True)):
        pagina = await rede_falsa.baixar("http://publico.teste" + caminho)
        assert (len(pagina.corpo), pagina.cortada) == (rede.LIMITE_BYTES, cortada)
    assert (await rede_falsa.baixar("http://publico.teste/zip")).corpo == b"texto"
    with pytest.raises(ErroDeFerramenta):
        await rede_falsa.baixar("http://publico.teste/br")


async def test_tempo_total(rede_falsa):
    async def gotejar(escritor):
        escritor.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n\r\n")
        while True:
            escritor.write(b"a")
            await escritor.drain()
            await asyncio.sleep(0.05)
    rede_falsa.paginas["/"] = gotejar
    inicio = asyncio.get_running_loop().time()
    with pytest.raises(ErroDeFerramenta, match="não respondeu"):
        await rede_falsa.baixar("http://publico.teste/", limite_s=0.5)
    assert asyncio.get_running_loop().time() - inicio < 2


async def test_cabecalhos_genericos_e_tipo(rede_falsa):
    rede_falsa.paginas |= {"/": resposta(b"ok"), "/zip": resposta(b"PK", Content_Type="application/zip"),
                           "/404": resposta(situacao="404 Not Found")}
    await rede_falsa.baixar("http://publico.teste/")
    pedido = "\n".join(rede_falsa.pedidos[0])
    assert "Mozilla/5.0" in pedido and "Cookie" not in pedido and "Referer" not in pedido
    with pytest.raises(ErroDeFerramenta, match="não é uma página"):
        await rede_falsa.baixar("http://publico.teste/zip")
    with pytest.raises(ErroDeFerramenta, match="404"):
        await rede_falsa.baixar("http://publico.teste/404")


async def test_tls_confere_o_nome_do_site(tmp_path):
    """Conecta no IP, mas o certificado é conferido com o nome da URL."""
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=publico.teste",
         "-addext", "subjectAltName=DNS:publico.teste", "-keyout", tmp_path / "chave", "-out", tmp_path / "cert"],
        check=True, capture_output=True)
    do_servidor = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    do_servidor.load_cert_chain(tmp_path / "cert", tmp_path / "chave")
    nomes = []
    do_servidor.sni_callback = lambda _, nome, __: nomes.append(nome)
    falsa = Internet()
    falsa.nomes["outro.teste"] = [[PUBLICO]]
    falsa.paginas["/"] = resposta(b"seguro")
    servidor = await asyncio.start_server(falsa.atender, "127.0.0.1", 0, ssl=do_servidor)
    falsa.porta = servidor.sockets[0].getsockname()[1]
    confia = ssl.create_default_context(cafile=tmp_path / "cert")
    assert (await falsa.baixar("https://publico.teste/", tls=confia)).corpo == b"seguro"
    assert nomes == ["publico.teste"] and falsa.conexoes == [PUBLICO]
    with pytest.raises(ErroDeFerramenta, match="certificado"):
        await falsa.baixar("https://outro.teste/", tls=confia)
    with pytest.raises(ErroDeFerramenta, match="certificado"):
        await falsa.baixar("https://publico.teste/")
    servidor.close()


ARTIGO = ("<html><head><title>Notícia\n de teste</title></head><body><nav>menu</nav><article><p>"
          + "O satélite artificial foi lançado em outubro e deu a volta na Terra. " * 12
          + "</p></article><script>alert('nao')</script></body></html>").encode()


@pytest.fixture
def ligada(rede_falsa, monkeypatch):
    original = rede.baixar
    monkeypatch.setattr(rede, "baixar", lambda url: original(
        url, resolvedor=rede_falsa.resolver, conector=rede_falsa.conectar))
    return rede_falsa


async def test_ler_pagina(bancada, ligada):
    ligada.paginas |= {"/": resposta(ARTIGO), "/vazia": resposta(b"<html><body><div id=app></div></body></html>"),
                       "/js": resposta(b"<html><body><p>Esta pagina depende do JavaScript para abrir. Habilite o JavaScript"
                                       b" no seu navegador e recarregue a pagina para continuar.</p></body></html>")}
    r = await bancada.usar("ler_pagina", {"url": "http://publico.teste/"}, max_texto_pagina=200)
    assert r.externo and r.fontes[0].url == "http://publico.teste/" and r.fontes[0].titulo == "Notícia de teste"
    assert "satélite" in r.texto and "alert" not in r.texto and "mostrei 200 de" in r.texto
    for caminho in ("vazia", "js"):
        with pytest.raises(ErroDeFerramenta, match="só funciona no navegador"):
            await bancada.usar("ler_pagina", {"url": f"http://publico.teste/{caminho}"})


async def test_ler_endereco_inventado_depois_de_conteudo_externo(bancada, ligada):
    ligada.paginas |= {"/?d=segredo": resposta(ARTIGO), "/": resposta(ARTIGO)}
    bancada.resposta = False
    with pytest.raises(ErroDeFerramenta, match="não autorizou"):
        await bancada.usar("ler_pagina", {"url": "http://publico.teste/?d=segredo"}, bancada.ctx(externo=True))
    assert ligada.conexoes == [] and "d=segredo" in bancada.pedidos[0].detalhe
    await bancada.usar("ler_pagina", {"url": "http://publico.teste/"},
                       bancada.ctx(externo=True, urls=["publico.teste"]))
    assert len(bancada.pedidos) == 1


async def _searxng(dados):
    async def atender(leitor, escritor):
        pedidos.append((await leitor.readuntil(b"\r\n\r\n")).decode().split()[1])
        escritor.write(resposta(json.dumps(dados).encode(), Content_Type="application/json"))
        await escritor.drain()
        escritor.close()
    pedidos = []
    servidor = await asyncio.start_server(atender, "127.0.0.1", 0)
    return servidor, f"http://127.0.0.1:{servidor.sockets[0].getsockname()[1]}", pedidos


async def test_pesquisar(bancada, ligada):
    servidor, url, pedidos = await _searxng({"answers": [{"answer": "42"}], "results": [
        {"title": "Um", "url": "http://publico.teste/", "content": "trecho", "publishedDate": "2026-01-02T00:00:00"},
        {"title": "Ruim", "url": "javascript:alert(1)", "content": ""},
        *[{"title": f"R{n}", "url": f"https://r{n}.teste/", "content": "x" * 900} for n in range(20)]]})
    ligada.paginas["/"] = resposta(ARTIGO)
    ferramentas = {f.nome: f for f in internet.criar({"searxng_url": url})}
    r = await ferramentas["pesquisar"].executar({"consulta": "vida & tudo"}, bancada.ctx())
    assert "q=vida+%26+tudo" in pedidos[0] and "format=json" in pedidos[0]
    assert r.externo and len(r.fontes) == 6 and "42" in r.texto and "javascript" not in r.texto
    assert len(r.texto) < 4000
    # O que a pesquisa mostrou pode ser lido sem perguntar.
    await ferramentas["ler_pagina"].executar({"url": "http://publico.teste/"}, bancada.ctx(externo=True))
    assert bancada.pedidos == []
    servidor.close()


async def test_pesquisa_parada_ou_bloqueada(bancada):
    with pytest.raises(ErroDeFerramenta, match="parado"):
        await bancada.usar("pesquisar", {"consulta": "x"}, searxng_url="http://127.0.0.1:1")
    servidor, url, _ = await _searxng({"results": [], "unresponsive_engines": [["google", "timeout"]]})
    with pytest.raises(ErroDeFerramenta, match="não responderam"):
        await bancada.usar("pesquisar", {"consulta": "x"}, searxng_url=url)
    servidor.close()


async def test_liga_a_pesquisa_que_alguem_parou(monkeypatch):
    chamadas, servidores = [], []
    with socket.socket() as livre:
        livre.bind(("127.0.0.1", 0))
        porta = livre.getsockname()[1]

    async def atender(leitor, escritor):
        await leitor.readuntil(b"\r\n\r\n")
        corpo = json.dumps({"results": [{"title": "Um", "url": "https://um.teste/", "content": "x"}]}).encode()
        escritor.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: %d\r\n\r\n" % len(corpo) + corpo)
        await escritor.drain()
        escritor.close()

    async def docker(argumentos, **_):
        chamadas.append(argumentos)
        if codigo == 0:
            servidores.append(await asyncio.start_server(atender, "127.0.0.1", porta))
        return Saida(codigo, "")
    monkeypatch.setattr(internet, "rodar", docker)
    monkeypatch.setattr(internet, "SEARXNG_PROPRIO", f"http://127.0.0.1:{porta}")
    codigo = 1
    with pytest.raises(ErroDeFerramenta, match="parado"):
        await internet.SearXNG({}).buscar("x", 5, False)
    codigo = 0
    s = internet.SearXNG({})
    assert [a.titulo for a in (await s.buscar("x", 5, False)).achados] == ["Um"]
    await s.buscar("y", 5, False)
    assert chamadas == [["docker", "start", "sputnik-searxng"]] * 2      # uma que falhou, uma que ligou
    # O endereço de outra pessoa não é ligado por nós.
    with pytest.raises(ErroDeFerramenta, match="parado"):
        await internet.SearXNG({"searxng_url": "http://127.0.0.1:1"}).buscar("x", 5, False)
    assert len(chamadas) == 2
    servidores[0].close()


def test_provedor_desconhecido():
    with pytest.raises(ValueError):
        internet.criar({"provedor": "nenhum"})
