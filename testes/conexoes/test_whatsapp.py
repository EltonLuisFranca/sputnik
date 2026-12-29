"""WhatsApp com um programa de mentira: nenhuma mensagem sai daqui."""

import asyncio
import json

import pytest

from cerebro.conexoes import whatsapp
from cerebro.contratos import Contexto, ErroDeFerramenta, Risco

FALSO = """
import json, pathlib, sys
aqui = pathlib.Path(__file__).parent
a = sys.argv[1:]
if a[0] == "contatos":
    print("5500900000001 | Ana Teste | familia | apelidos: aninha, mana")
elif a[0] == "buscar":
    if "bia" in a[-1].lower():
        print("5500900000002 | Bia Um")
        print("5500900000003 | Bia Dois")
    if "caio" in a[-1].lower():
        print("5500900000004 | Caio")
elif a[0] == "ler":
    print('CONTATO | 01/02 10:00:00 | ts=1 | id=A1 | conversation | "Chego\\\\n\\u00e0s 15h"'.replace("\\\\n", " "))
    print("DONO | 01/02 10:01:00 | ts=2 | id=A2 | audioMessage | null")
elif a[0] == "enviar":
    (aqui / "enviado").write_text(json.dumps([a[1], sys.stdin.read()]))
    print("ENVIADA para x | id=1")
    print("entrega: entregue no celular")
"""


@pytest.fixture
def mesa(tmp_path):
    script = tmp_path / "wa.py"
    script.write_text(FALSO)
    w = whatsapp.criar({"whatsapp": {"script": str(script)}})
    pedidos = []

    def ctx(resposta=True):
        async def confirmar(p):
            pedidos.append(p)
            return resposta
        return Contexto(False, confirmar, lambda *_: None)
    return w, ctx, pedidos, tmp_path / "enviado"


async def test_ler(mesa):
    w, ctx, _, _ = mesa
    r = await w.ler({"contato": "a mana"}, ctx())
    assert r.externo and "Contato: Chego" in r.texto and "A pessoa: [áudio]" in r.texto and "DONO" not in r.texto


async def test_enviar_so_com_autorizacao(mesa):
    w, ctx, pedidos, enviado = mesa
    with pytest.raises(ErroDeFerramenta, match="Nada foi enviado"):
        await w.enviar({"contato": "Ana Teste", "mensagem": "- oi"}, ctx(False))
    assert not enviado.exists()
    r = await w.enviar({"contato": "caio", "mensagem": "- oi, chego às 15h"}, ctx())
    assert json.loads(enviado.read_text()) == ["5500900000004", "- oi, chego às 15h"] and "entregue" in r.texto
    assert pedidos[-1].risco is Risco.SEMPRE
    assert "+5500900000004" in pedidos[-1].detalhe and "- oi, chego às 15h" in pedidos[-1].detalhe


async def test_na_duvida_pergunta(mesa):
    w, ctx, pedidos, enviado = mesa
    for nome, erro in (("bia", "2 contatos parecidos"), ("zeca", "Não achei")):
        with pytest.raises(ErroDeFerramenta, match=erro):
            await w.enviar({"contato": nome, "mensagem": "oi"}, ctx())
    assert not pedidos and not enviado.exists()


async def test_nao_envia_duas_vezes(mesa):
    w, ctx, pedidos, enviado = mesa
    ana = {"contato": "mana", "mensagem": "Chego às 3 da tarde."}
    # Pedido e complemento correndo juntos, com palavras diferentes: sai um só.
    juntos = await asyncio.gather(w.enviar(ana, ctx()), w.enviar({"contato": "Ana Teste", "mensagem": "Oi! Vou às 15h, tá?"}, ctx()),
                                  return_exceptions=True)
    assert "Enviada para" in juntos[0].texto and "já foi enviada" in str(juntos[1])
    assert len(pedidos) == 1 and "3 da tarde" in enviado.read_text()
    with pytest.raises(ErroDeFerramenta, match="já foi enviada"):       # de novo, depois
        await w.enviar({**ana, "mensagem": "chego as 3 da tarde"}, ctx())
    assert len(pedidos) == 1
    await w.enviar({**ana, "mensagem": "Quer que eu leve pão?"}, ctx())     # outra mensagem passa, com aviso
    assert "já enviou outra mensagem" in pedidos[-1].detalhe
