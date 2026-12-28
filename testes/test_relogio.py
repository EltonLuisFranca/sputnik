import asyncio

import pytest

from cerebro.contratos import Contexto, ErroDeFerramenta
from cerebro.relogio import Relogios, por_extenso


async def _nao(_):
    return False


CTX = Contexto(externo=False, confirmar=_nao, informar=lambda *a: None)


class Cena:
    def __init__(self, pasta):
        self.hora, self.msgs, self.fins, self.arquivo = 1000.0, [], [], pasta / "relogios.json"
        self.r = self.novo()

    def novo(self):
        return Relogios(self.arquivo, self.msgs.append, self.fins.append, lambda: self.hora)

    async def pedir(self, **args):
        return (await self.r.ferramentas()[0].executar(args, CTX)).texto


@pytest.fixture
def cena(tmp_path):
    return Cena(tmp_path)


async def test_cronometra_pausa_e_continua(cena):
    assert await cena.pedir(acao="iniciar", nome="Relatório") == "Relatório iniciado."
    cena.hora += 90
    assert await cena.pedir(acao="pausar") == "Relatório: 1 minuto e 30 segundos, pausado."
    cena.hora += 500
    await cena.pedir(acao="continuar")
    cena.hora += 10
    assert await cena.pedir(acao="parar") == "Relatório parado em 1 minuto e 40 segundos."
    assert cena.msgs[-1]["situacao"] == "removido" and cena.r.mensagens() == []


async def test_contagem_regressiva_avisa_no_fim(cena):
    await cena.pedir(acao="iniciar", nome="Café", segundos=0.05)
    cena.hora += 0.06
    await asyncio.sleep(0.12)
    assert cena.fins == ["Acabou o tempo: Café."] and cena.msgs[-1]["situacao"] == "fim"


async def test_sobrevive_ao_reinicio(cena):
    await cena.pedir(acao="iniciar", minutos=5)
    await cena.r.encerrar()
    cena.hora += 60
    cena.r = cena.novo()
    await cena.r.iniciar()
    assert await cena.pedir(acao="situacao") == "Timer: faltam 4 minutos."
    await cena.r.encerrar()


async def test_contagem_que_venceu_desligado_avisa_ao_voltar(cena):
    await cena.pedir(acao="iniciar", minutos=1)
    await cena.r.encerrar()
    cena.hora += 600
    cena.r = cena.novo()
    await cena.r.iniciar()
    await asyncio.sleep(0.05)
    assert cena.fins == ["Acabou o tempo."]


async def test_dois_ao_mesmo_tempo_pedem_o_nome(cena):
    await cena.pedir(acao="iniciar", nome="Bolo", minutos=30)
    await cena.pedir(acao="iniciar", nome="Estudo")
    with pytest.raises(ErroDeFerramenta, match="Bolo, Estudo"):
        await cena.pedir(acao="parar")
    assert "Estudo parado" in await cena.pedir(acao="parar", nome="estudo")
    await cena.r.encerrar()


async def test_arquivo_estragado_nao_impede_de_iniciar(cena):
    cena.arquivo.write_text("{")
    await cena.r.iniciar()
    assert cena.r.mensagens() == []


def test_por_extenso():
    assert por_extenso(3725) == "1 hora, 2 minutos e 5 segundos" and por_extenso(0) == "0 segundos"
