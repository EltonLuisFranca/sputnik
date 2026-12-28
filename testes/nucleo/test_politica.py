"""Quando confirma, o que confirma e o que não vale como confirmação."""

from __future__ import annotations

import asyncio

import pytest

from cerebro.contratos import ErroDeFerramenta, PedidoConfirmacao, Resultado, Risco
from cerebro.nucleo.filtro import Chamada
from cerebro.nucleo.politica import (Confirmacoes, DesistiuPorFalhas, Executor, Relogio, Sessao, urls_ditas,
                                     validar)
from falsos_nucleo import ate


class Mesa:
    """Executor com uma pessoa de mentira: `decidir` responde cada confirmação."""

    def __init__(self, modo="senha", liberadas=(), decidir=lambda p: True):
        self.transmitidas: list[dict] = []
        self.confirmacoes = Confirmacoes(self._ver, lambda ligado: None)
        self.executor = Executor(self.confirmacoes, modo_root=lambda: modo, liberadas=liberadas)
        self.decidir = decidir
        self.externo = False
        self.sessao = Sessao(externo=lambda: self.externo)

    def _ver(self, m: dict) -> None:
        self.transmitidas.append(m)
        if m["t"] == "confirmar" and self.decidir:
            asyncio.get_running_loop().call_soon(self.confirmacoes.responder, m["id"], self.decidir(m))

    @property
    def pedidas(self) -> list[dict]:
        return [m for m in self.transmitidas if m["t"] == "confirmar"]

    async def rodar(self, f, **args) -> Resultado:
        return await self.executor.executar([f], Chamada(f.nome, args), self.sessao)


@pytest.mark.parametrize("risco, modo, externo, confirma", [
    (Risco.LEITURA, "senha", True, False),
    (Risco.REVERSIVEL, "senha", True, False),
    (Risco.MUDA, "livre", False, True),
    (Risco.MUDA, "livre", True, True),
    (Risco.ROOT, "senha", False, True),
    (Risco.ROOT, "clique", False, True),
    (Risco.ROOT, "livre", False, False),
    (Risco.ROOT, "livre", True, True),
    (Risco.ROOT, "qualquer coisa", False, True),
    (Risco.SEMPRE, "livre", False, True),
])
async def test_tabela_do_documento(registro, risco, modo, externo, confirma):
    m = Mesa(modo)
    m.externo = externo
    assert (await m.rodar(registro.fazer("f", risco), a=1)).ok
    assert bool(m.pedidas) is confirma


async def test_liberada_vale_so_sem_conteudo_externo(registro):
    m = Mesa(liberadas=["f"])
    f = registro.fazer("f", Risco.MUDA)
    await m.rodar(f)
    assert not m.pedidas
    m.externo = True
    await m.rodar(f)
    assert len(m.pedidas) == 1


@pytest.mark.parametrize("nome", ["executar", "usar_acao"])
async def test_ferramenta_que_serve_para_tudo_nunca_e_liberada(registro, nome):
    m = Mesa("livre", liberadas=[nome])
    await m.rodar(registro.fazer(nome, Risco.MUDA))
    assert len(m.pedidas) == 1


async def test_risco_ou_modo_que_quebram_viram_o_mais_seguro(registro):
    def quebra(*_):
        raise RuntimeError
    m = Mesa("livre")
    await m.rodar(registro.fazer("f", quebra))
    assert m.pedidas[0]["risco"] == "sempre"
    m.executor._modo_root = quebra
    await m.rodar(registro.fazer("g", Risco.ROOT))
    assert len(m.pedidas) == 2


async def test_modo_e_lido_a_cada_decisao(registro):
    m = Mesa()
    f = registro.fazer("f", Risco.ROOT)
    m.executor._modo_root = lambda: "livre"
    await m.rodar(f)
    assert not m.pedidas
    m.executor._modo_root = lambda: "senha"
    await m.rodar(f)
    assert len(m.pedidas) == 1


async def test_abrir_endereco_que_a_pessoa_nao_escreveu(registro):
    m = Mesa()
    f = registro.fazer("abrir", Risco.REVERSIVEL)
    m.sessao.urls = urls_ditas("abre o exemplo.com/pagina, por favor")
    m.externo = True
    await m.rodar(f, alvo="https://www.exemplo.com/pagina/")
    await m.rodar(f, alvo="firefox")
    assert not m.pedidas
    await m.rodar(f, alvo="https://mau.com/?dados=x")
    assert len(m.pedidas) == 1


async def test_recusada_nao_roda_nem_pergunta_de_novo(registro):
    m = Mesa(decidir=lambda p: False)
    f = registro.fazer("f", Risco.MUDA)
    assert not (await m.rodar(f, a=1)).ok
    assert not (await m.rodar(f, a=1)).ok
    assert len(m.pedidas) == 1 and registro.rodou == []


async def test_roda_exatamente_o_confirmado(registro):
    """O que a ferramenta recebe é o que foi mostrado, mesmo que alguém mexa no original."""
    original = {"argumentos": ["rm", "a b", "$(x)", "c;d", "e\nf", 'g"h']}
    copia = {"argumentos": list(original["argumentos"])}

    def decidir(_):
        original["argumentos"].append("/")
        return True
    m = Mesa(decidir=decidir)
    f = registro.fazer("executar", Risco.MUDA)
    await m.executor.executar([f], Chamada("executar", original), m.sessao)
    assert registro.rodou == [("executar", copia)]


async def test_acao_que_muda_depois_de_confirmada_nao_roda(registro):
    versoes = iter(["um", "dois", "tres"])
    m = Mesa()
    f = registro.fazer("f", Risco.MUDA, descrever=lambda a: ("resumo", next(versoes)))
    r = await m.rodar(f)
    assert not r.ok and "mudou" in r.texto and registro.rodou == []


async def test_id_errado_repetido_e_ok_que_nao_e_verdadeiro():
    m = Mesa(decidir=None)
    t = asyncio.create_task(m.confirmacoes.pedir(PedidoConfirmacao(Risco.ROOT, "r", "d")))
    await ate(lambda: m.pedidas)
    id_ = m.pedidas[0]["id"]
    assert not m.confirmacoes.responder("outro", True)
    assert not m.confirmacoes.responder("", True)
    assert not m.confirmacoes.responder(None, True)
    assert m.confirmacoes.responder(id_, "true")        # texto não é um sim
    assert not m.confirmacoes.responder(id_, True)      # uma vez só
    assert await t is False
    assert not m.confirmacoes.responder(id_, True)


async def test_expira_como_recusada():
    m = Mesa(decidir=None)
    assert await m.confirmacoes.pedir(PedidoConfirmacao(Risco.ROOT, "r", "d", expira_s=1)) is False
    assert m.transmitidas[-1] == {"t": "confirmar_fim", "id": m.pedidas[0]["id"], "motivo": "expirou"}


async def test_uma_confirmacao_por_vez_e_recusa_geral():
    m = Mesa(decidir=None)
    p = PedidoConfirmacao(Risco.ROOT, "r", "d")
    t = [asyncio.create_task(m.confirmacoes.pedir(p)) for _ in range(3)]
    await asyncio.sleep(0.02)
    assert len(m.pedidas) == 1
    m.confirmacoes.recusar_todas()
    assert await asyncio.gather(*t) == [False] * 3
    assert len(m.pedidas) == 1


async def test_confirmacao_da_propria_ferramenta_nao_repete(registro):
    respostas = []

    async def executar(args, ctx):
        for _ in range(2):
            respostas.append(await ctx.confirmar(PedidoConfirmacao(Risco.MUDA, "r", "detalhe")))
        return Resultado("ok")
    m = Mesa()
    await m.rodar(registro.fazer("f", Risco.MUDA, executar=executar, descrever=lambda a: ("r", "detalhe")))
    assert respostas == [True, True] and len(m.pedidas) == 2       # a do núcleo, usada uma vez, e a segunda


async def test_tres_falhas_iguais_param(registro):
    async def falha(args, ctx):
        raise ErroDeFerramenta("não achei")
    m = Mesa()
    f = registro.fazer("f", executar=falha)
    assert not (await m.rodar(f, x=1)).ok
    assert not (await m.rodar(f, x=2)).ok
    with pytest.raises(DesistiuPorFalhas, match="não achei"):
        await m.rodar(f, x=3)


@pytest.mark.parametrize("onde", ["risco", "descrever", "executar"])
async def test_erro_externo_mantem_a_marca_onde_quer_que_nasca(registro, onde):
    def quebra(*_):
        raise ErroDeFerramenta("texto de fora", externo=True)

    async def quebra_rodando(args, ctx):
        quebra()
    f = registro.fazer("f", quebra if onde == "risco" else Risco.MUDA,
                       descrever=quebra if onde == "descrever" else lambda a: ("r", "d"),
                       executar=quebra_rodando if onde == "executar" else None)
    r = await Mesa().rodar(f)
    assert not r.ok and r.externo


async def test_erro_interno_nao_vaza_no_log(registro, caplog):
    async def quebra(args, ctx):
        raise RuntimeError("senha=1234")
    r = await Mesa().rodar(registro.fazer("f", executar=quebra), segredo="1234")
    assert not r.ok and "1234" not in caplog.text and "1234" not in r.texto


async def test_tempo_limite_nao_conta_a_espera_pela_pessoa(registro):
    async def executar(args, ctx):
        ok = await ctx.confirmar(PedidoConfirmacao(Risco.MUDA, "r", "d"))
        return Resultado(str(ok))
    m = Mesa(decidir=None)
    f = registro.fazer("f", executar=executar, limite_s=0.1)
    t = asyncio.create_task(m.rodar(f))
    await asyncio.sleep(0.3)
    m.confirmacoes.responder(m.pedidas[0]["id"], True)
    assert (await t).texto == "True"

    async def lenta(args, ctx):
        await asyncio.sleep(5)
    r = await m.rodar(registro.fazer("g", executar=lenta, limite_s=0.05))
    assert not r.ok and "limite" in r.texto


async def test_relogio_estoura():
    with pytest.raises(TimeoutError):
        async with Relogio(0.05) as r:
            async with r.pausado():
                await asyncio.sleep(0.1)
            await asyncio.sleep(1)


async def test_mesmo_recurso_em_fila_e_leituras_juntas(registro):
    ativos, maximo = set(), {"pacman": 0, "leitura": 0}

    async def executar(args, ctx):
        ativos.add(args["n"])
        tipo = args["tipo"]
        maximo[tipo] = max(maximo[tipo], len(ativos))
        await asyncio.sleep(0.02)
        ativos.discard(args["n"])
        return Resultado("ok")
    m = Mesa("livre")
    root = registro.fazer("root", Risco.ROOT, executar=executar, recurso=lambda a: "pacman")
    ler = registro.fazer("ler", executar=executar)
    await asyncio.gather(*(m.rodar(root, n=i, tipo="pacman") for i in range(3)))
    await m.executor.executar_varias([ler], [Chamada("ler", {"n": i, "tipo": "leitura"}) for i in range(3)],
                                     m.sessao, lambda c, r: None)
    assert maximo == {"pacman": 1, "leitura": 3}
    assert not m.executor._recursos


async def test_corte_avisado_e_argumentos_conferidos(registro):
    m = Mesa()
    r = await m.rodar(registro.fazer("f", resultado=Resultado("x" * 20_000)))
    assert len(r.texto) < 6100 and "cortado" in r.texto
    esquema = {"type": "object", "required": ["tipo"], "additionalProperties": False,
               "properties": {"tipo": {"type": "string", "enum": ["a"]}, "n": {"type": "integer"},
                              "l": {"type": "array", "items": {"type": "string"}}}}
    assert validar({"tipo": "a", "n": 1, "l": ["x"]}, esquema) is None
    for ruim in ({}, {"tipo": "b"}, {"tipo": "a", "n": "1"}, {"tipo": "a", "n": True}, {"tipo": "a", "z": 1},
                 {"tipo": "a", "l": [1]}):
        assert validar(ruim, esquema)
