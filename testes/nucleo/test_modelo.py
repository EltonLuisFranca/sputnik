from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from cerebro.config import PADRAO
from cerebro.nucleo.modelo import AO_VIVO, FUNDO, ErroDoModelo, Fila, Ollama, ServidorForaDoAr
from cerebro.nucleo.vigia import Vigia


def linhas(*mensagens) -> bytes:
    return b"".join(json.dumps(m).encode() + b"\n" for m in mensagens)


def ollama(tratar, **mudancas) -> Ollama:
    return Ollama(PADRAO["modelo"] | mudancas, httpx.MockTransport(tratar))


def servidor(corpo: bytes, capacidades=("tools", "thinking"), pedidos=None):
    def tratar(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": list(capacidades)})
        if pedidos is not None:
            pedidos.append(json.loads(r.content))
        return httpx.Response(200, content=corpo)
    return tratar


async def test_raciocinio_nunca_aparece_e_contexto_explicito():
    pedidos, visto = [], []
    o = ollama(servidor(linhas({"message": {"thinking": "SEGREDO"}}, {"message": {"content": "<think>SEGREDO"}},
                               {"message": {"content": "</think>Olá"}}, {"done": True}), pedidos=pedidos),
               raciocinio_conversa="desligado")
    g = await o.gerar([{"role": "user", "content": "oi"}], ao_texto=visto.append)
    assert g.texto == "Olá" and "SEGREDO" not in "".join(visto)
    assert pedidos[0]["options"]["num_ctx"] == PADRAO["modelo"]["contexto"]
    assert pedidos[0]["think"] is False and pedidos[0]["keep_alive"]


async def test_raciocinio_suprimido_para_modelo_que_ignora_o_pedido():
    pedidos = []
    o = ollama(servidor(linhas({"done": True}), pedidos=pedidos), raciocinio_conversa="suprimido")
    await o.gerar([{"role": "user", "content": "oi"}])
    assert pedidos[0]["messages"][-1]["role"] == "assistant"


async def test_modelo_sem_ferramentas_e_modelo_ausente():
    with pytest.raises(ErroDoModelo, match="ferramentas"):
        await ollama(servidor(b"", capacidades=["completion"])).gerar([])
    with pytest.raises(ErroDoModelo, match="instalado"):
        await ollama(lambda r: httpx.Response(404)).gerar([])


async def test_falta_de_memoria_tem_mensagem_clara():
    with pytest.raises(ErroDoModelo, match="memória"):
        await ollama(servidor(linhas({"error": "model requires more system memory"}))).gerar([])


async def test_chamada_mal_escrita_nao_e_falha_do_servidor():
    erro = {"error": "Value looks like object, but can't find closing '}' symbol"}

    def recusa(r: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"capabilities": ["tools"]}) if r.url.path == "/api/show" else httpx.Response(500, json=erro)
    assert (await ollama(recusa).gerar([])).malformada
    assert (await ollama(servidor(linhas({"message": {"content": "Vou criar."}}, erro))).gerar([])).malformada


async def test_conversa_toma_a_vez_da_tarefa():
    ordem, fila = [], Fila(1)

    async def fundo():
        while True:
            pedido = None
            async with fila.vaga(FUNDO, lambda: pedido.cancel()):
                pedido = asyncio.create_task(asyncio.sleep(0.05))
                ordem.append("fundo começa")
                try:
                    await pedido
                    ordem.append("fundo termina")
                    return
                except asyncio.CancelledError:
                    ordem.append("fundo cede")

    async def ao_vivo():
        async with fila.vaga(AO_VIVO):
            ordem.append("ao vivo")

    t = asyncio.create_task(fundo())
    outra = asyncio.create_task(fundo())
    await asyncio.sleep(0.01)
    await ao_vivo()
    await asyncio.gather(t, outra)
    assert ordem[:3] == ["fundo começa", "fundo cede", "ao vivo"]
    assert ordem.count("fundo termina") == 2


async def test_ollama_refaz_a_geracao_que_cedeu():
    chamadas = {"n": 0}

    async def tratar(r: httpx.Request) -> httpx.Response:
        if r.url.path == "/api/show":
            return httpx.Response(200, json={"capabilities": ["tools"]})
        chamadas["n"] += 1
        quem = json.loads(r.content)["messages"][0]["content"]
        if quem == "tarefa" and chamadas["n"] == 1:
            await asyncio.sleep(30)
        return httpx.Response(200, content=linhas({"message": {"content": quem}}))

    o = ollama(tratar)
    t = asyncio.create_task(o.gerar([{"role": "user", "content": "tarefa"}], prioridade=FUNDO))
    await asyncio.sleep(0.02)
    assert (await asyncio.wait_for(o.gerar([{"role": "user", "content": "conversa"}]), 2)).texto == "conversa"
    assert (await asyncio.wait_for(t, 2)).texto == "tarefa"
    # Cancelar de verdade não vira nova tentativa.
    chamadas["n"] = 0
    t = asyncio.create_task(o.gerar([{"role": "user", "content": "tarefa"}], prioridade=FUNDO))
    await asyncio.sleep(0.02)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert (await asyncio.wait_for(o.gerar([{"role": "user", "content": "x"}]), 2)).texto == "x"


async def test_vigia_avisa_uma_vez_e_volta_sozinha():
    no_ar = False

    def tratar(r):
        if not no_ar:
            raise httpx.ConnectError("fora")
        return servidor(linhas({"message": {"content": "voltei"}}))(r)

    avisos, voltas = [], []

    async def voltou():
        voltas.append(1)

    v = Vigia(ollama(tratar), ao_cair=avisos.append, ao_voltar=voltou, esperas=(0.01, 0.02))
    t = asyncio.create_task(v.vigiar())
    with pytest.raises(ServidorForaDoAr):
        await v.gerar([{"role": "user", "content": "oi"}])
    tarefa = asyncio.create_task(v.gerar([{"role": "user", "content": "oi"}], prioridade=FUNDO))
    await asyncio.sleep(0.1)
    assert len(avisos) == 1 and not tarefa.done()
    no_ar = True
    assert (await asyncio.wait_for(tarefa, 2)).texto == "voltei"
    assert voltas
    t.cancel()
