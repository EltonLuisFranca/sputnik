from __future__ import annotations

import asyncio
import json

import httpx

from cerebro.config import PADRAO
from cerebro.nucleo.modelo import Ollama
from cerebro.nucleo.placa import MB, Placa

NOME = PADRAO["modelo"]["nome"]


def montar(tmp_path, livre_mb: int, carregado: list, pedidos: list) -> Ollama:
    pasta = tmp_path / "card1/device"
    pasta.mkdir(parents=True)
    (pasta / "mem_info_vram_total").write_text(str(12000 * MB))
    (pasta / "mem_info_vram_used").write_text(str((12000 - livre_mb) * MB))

    def tratar(r: httpx.Request) -> httpx.Response:
        match r.url.path:
            case "/api/show":
                return httpx.Response(200, json={"capabilities": ["tools"], "model_info": {
                    "x.block_count": 36, "x.attention.head_count": 32, "x.attention.head_count_kv": 8,
                    "x.embedding_length": 4096, "x.vision.block_count": 27}})
            case "/api/tags":
                return httpx.Response(200, json={"models": [{"name": NOME, "size": 5800 * MB}]})
            case "/api/ps":
                return httpx.Response(200, json={"models": carregado})
        pedidos.append(json.loads(r.content))
        return httpx.Response(200, content=b'{"done": true}\n')
    return Ollama(PADRAO["modelo"], httpx.MockTransport(tratar), Placa(1200, tmp_path))


async def test_carrega_inteiro_com_folga_e_em_parte_sem_ela(tmp_path):
    pedidos: list = []
    await montar(tmp_path / "a", 10000, [], pedidos).gerar([])
    await montar(tmp_path / "b", 5000, [], pedidos).gerar([])
    await montar(tmp_path / "c", 500, [], pedidos).gerar([])
    await montar(tmp_path / "d", 500, [{"name": NOME, "size_vram": 1}], pedidos).gerar([])
    inteiro, parte, nada, ja_carregado = (p["options"].get("num_gpu") for p in pedidos)
    assert inteiro is None and 10 < parte < 25 and nada == 0 and ja_carregado is None


async def test_solta_o_modelo_quando_a_memoria_acaba(tmp_path):
    for livre, soltou in ((500, True), (2000, False)):
        pedidos: list = []
        o = montar(tmp_path / str(livre), livre, [{"name": NOME, "size_vram": 1}], pedidos)
        t = asyncio.create_task(o.vigiar_placa(0.01))
        await asyncio.sleep(0.1)
        t.cancel()
        assert bool(pedidos) is soltou and all(p["keep_alive"] == 0 for p in pedidos)
