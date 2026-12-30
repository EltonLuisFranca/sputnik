from __future__ import annotations

import asyncio
import json
import stat

import pytest

from cerebro.contratos import Fonte, Resultado, Risco
from cerebro.nucleo.filtro import Chamada
from cerebro.nucleo.modelo import ErroDoModelo, Geracao, ServidorForaDoAr
from falsos_nucleo import ModeloFalso, ate, chamar, dizer


class VozFalsa:
    def __init__(self):
        self.ditas, self.eventos, self.ouvinte = [], [], None

    async def iniciar(self, ouvinte):
        self.ouvinte = ouvinte

    async def encerrar(self): ...

    async def mudo(self, ligado):
        self.eventos.append(("mudo", ligado))

    async def falar_segurando(self, ligado):
        self.eventos.append(("falar", ligado))

    async def dizer(self, texto):
        self.ditas.append(texto)
        self.ouvinte.falando(True)

    async def calar(self):
        self.eventos.append(("calar", None))

    async def abrir_janela(self, segundos):
        self.eventos.append(("janela", segundos))

    def esperar(self, nomes):
        self.esperados = nomes


def segurar():
    """Um portão: a ferramenta só termina quando `solta.set()`."""
    solta = asyncio.Event()

    async def executar(args, ctx):
        await solta.wait()
        return Resultado("terminou")
    return solta, executar


async def test_resposta_em_pedacos_com_fontes(montar, registro):
    f = registro.fazer("pesquisar", resultado=Resultado("5,42", externo=True, fontes=(Fonte("BC", "https://bc"),)))
    c, card = await montar(ModeloFalso([chamar("pesquisar"), dizer("O dólar está em 5,42.")]), [f])
    card.mandar(t="pedido", texto="dólar")
    fim = await card.tipo("texto_fim")
    assert fim["fontes"] == [{"titulo": "BC", "url": "https://bc"}]
    assert len([m for m in card.recebidas if m["t"] == "texto"]) > 1
    estados = [m["estado"] for m in card.recebidas if m["t"] == "estado"]
    assert estados[-2:] == ["pensando", "respondendo"]
    card.limpar()
    card.mandar(t="fechar")
    await card.tipo("estado", estado="repouso")


async def test_pedido_novo_nao_espera_ferramenta_lenta(montar, registro):
    solta, executar = segurar()
    c, card = await montar(ModeloFalso([chamar("lenta"), dizer("São nove horas."), dizer("A lenta acabou.")]),
                           [registro.fazer("lenta", executar=executar)])
    card.mandar(t="pedido", texto="faz a lenta")
    await ate(lambda: registro.rodou)
    card.mandar(t="pedido", texto="que horas são?")
    await ate(lambda: "nove horas" in card.texto())
    await ate(lambda: len(c.maestro.atendimentos) == 1)
    solta.set()
    await ate(lambda: "A lenta acabou." in card.texto())
    await ate(lambda: not c.maestro.atendimentos)


async def test_tarefas_em_paralelo_com_limite_e_falha_isolada(montar, registro):
    solta, executar = segurar()

    def conforme(mensagens):
        if len(mensagens) > 3:
            return dizer("Resultado.")
        return RuntimeError("x") if "ruim" in str(mensagens) else chamar("lenta")
    c, card = await montar(ModeloFalso([], [conforme] * 20), [registro.fazer("lenta", executar=executar, grupo="g")],
                           tarefas={"simultaneas": 2})
    ts = [c.gerente.criar(n, n, ["g"], externo=False, por_voz=False, urls=frozenset())
          for n in ("ruim", "a", "b", "c")]
    await ate(lambda: len(registro.rodou) == 2)
    await asyncio.sleep(0.02)
    assert len(registro.rodou) == 2 and ts[3].passo == "Na fila"
    assert ts[0].situacao == "falhou"
    solta.set()
    await ate(lambda: not c.gerente.ativas())
    assert [t.situacao for t in ts] == ["falhou", "pronta", "pronta", "pronta"]
    await card.tipo("tarefa", id="t4", situacao="pronta")


async def test_cancelar_encerra_de_verdade_so_a_pedida(montar, registro):
    encerradas = []

    async def executar(args, ctx):
        try:
            await asyncio.sleep(30)
        except asyncio.CancelledError:
            encerradas.append(args["n"])
            raise
    f = registro.fazer("lenta", executar=executar, demorada=True, descrever=lambda a: (f"Tarefa {a['n']}", "d"))
    duas = Geracao(chamadas=[Chamada("lenta", {"n": 1}), Chamada("lenta", {"n": 2})])
    c, card = await montar(ModeloFalso([duas, dizer("Comecei."), chamar("cancelar_tarefa", id="t1"),
                                        dizer("Cancelei.")]), [f])
    card.mandar(t="pedido", texto="faz duas")
    await ate(lambda: len(registro.rodou) == 2)
    await ate(lambda: not c.maestro.atendimentos)
    card.mandar(t="pedido", texto="cancela a primeira")
    await card.tipo("tarefa", id="t1", situacao="cancelada")
    assert encerradas == [1] and [t.id for t in c.gerente.ativas()] == ["t2"]
    card.mandar(t="cancelar", id="t2")
    await card.tipo("tarefa", id="t2", situacao="cancelada")
    assert encerradas == [1, 2]


async def test_limite_de_passos_e_de_tempo(montar, registro):
    modelo = ModeloFalso([], [*(chamar("ler", n=i) for i in range(2)), dizer("O que deu.")])
    c, card = await montar(modelo, [registro.fazer("ler", grupo="g")], tarefas={"passos": 3, "limite_s": 0.2})
    t = c.gerente.criar("x", "x", ["g"], externo=False, por_voz=False, urls=frozenset())
    await ate(lambda: not c.gerente.ativas())
    assert t.resultado == "O que deu." and len(registro.rodou) == 2
    assert modelo.oferecidas == [["ler"], ["ler"], []]      # no último passo, só resta responder

    async def eterna(_):
        await asyncio.sleep(30)
    modelo.roteiro_tarefa = [eterna]
    t = c.gerente.criar("y", "y", ["g"], externo=False, por_voz=False, urls=frozenset())
    await ate(lambda: t.situacao != "rodando")
    assert t.situacao == "falhou" and "tempo" in t.resultado


async def test_parar_tudo(montar, registro):
    voz = VozFalsa()
    _, executar = segurar()
    c, card = await montar(ModeloFalso([chamar("lenta"), chamar("fundo"), dizer("ok"), chamar("gravar")]),
                           [registro.fazer("lenta", executar=executar),
                            registro.fazer("fundo", executar=executar, demorada=True),
                            registro.fazer("gravar", Risco.MUDA)], voz=voz)
    for texto in ("um", "dois", "três"):
        card.mandar(t="pedido", texto=texto)
        await asyncio.sleep(0.03)
    await card.tipo("confirmar")
    assert c.maestro.atendimentos and c.gerente.ativas()
    card.mandar(t="parar_tudo")
    await card.tipo("feito", de="parar_tudo")
    assert not c.maestro.atendimentos and not c.gerente.ativas() and not c.confirmacoes.pendente
    assert "gravar" not in registro.nomes()
    assert c.estados.mudo and ("mudo", True) in voz.eventos and ("calar", None) in voz.eventos


async def test_botao_de_parar_mantem_o_microfone(montar, registro):
    voz = VozFalsa()
    _, executar = segurar()
    c, card = await montar(ModeloFalso([chamar("fundo"), dizer("ok"), chamar("lenta"), chamar("gravar")]),
                           [registro.fazer("lenta", executar=executar),
                            registro.fazer("fundo", executar=executar, demorada=True),
                            registro.fazer("gravar", Risco.MUDA)], voz=voz)
    for texto in ("um", "dois", "três"):
        card.mandar(t="pedido", texto=texto)
        await asyncio.sleep(0.03)
    await card.tipo("confirmar")
    assert c.maestro.atendimentos and c.gerente.ativas()
    card.limpar()
    card.mandar(t="parar")
    await ate(lambda: "Parei." in card.texto())
    assert not c.maestro.atendimentos and not c.gerente.ativas() and not c.confirmacoes.pendente
    assert "gravar" not in registro.nomes()
    assert c.estados.atual == "repouso" and not c.estados.mudo and ("mudo", True) not in voz.eventos


async def test_parar_enquanto_pensa_e_enquanto_responde(montar):
    async def eterna(_):
        await asyncio.sleep(30)
    voz = VozFalsa()
    modelo = ModeloFalso([eterna, eterna, dizer("palavra. " * 5000)])
    c, card = await montar(modelo, voz=voz)
    await ate(lambda: c.saida.voz)
    card.mandar(t="pedido", texto="um")
    await card.tipo("estado", estado="pensando")
    card.mandar(t="parar")
    await ate(lambda: "Parei." in card.texto())
    assert c.estados.atual == "repouso" and not voz.ditas

    c.frase("dois")         # por voz, "para" vale mesmo antes de ele usar uma ferramenta
    await ate(lambda: len(modelo.roteiro) == 1)
    c.frase("para")
    await ate(lambda: voz.ditas == ["Parei."])
    assert not c.maestro.atendimentos
    c.falando(False)

    card.limpar()
    c.frase("conta uma história")
    await ate(lambda: len(voz.ditas) > 1)
    card.mandar(t="parar")
    await ate(lambda: not c.maestro.atendimentos)
    await asyncio.sleep(0.05)
    assert voz.eventos[-1] == ("calar", None) and not c.estados.janela
    assert "palavra." in card.texto() and "Parei." not in card.texto()     # o que já escreveu continua lá


async def test_resultado_de_ferramenta_demorada_e_resumido_sem_ferramentas(montar, registro):
    f = registro.fazer("chamar_claude", resultado=Resultado("detalhe " * 50, externo=True), demorada=True)
    modelo = ModeloFalso([chamar("chamar_claude"), dizer("Pedi ao Claude."), dizer("O Claude terminou.")])
    c, card = await montar(modelo, [f])
    assert "chamar_claude" in c.maestro._instrucoes
    card.mandar(t="pedido", texto="refatora")
    await ate(lambda: "detalhe" in card.texto())
    assert "O Claude terminou." in card.texto() and modelo.oferecidas[-1] == []
    assert c.maestro.conversa.externo


async def test_voz_fala_so_quando_o_pedido_veio_por_voz(montar):
    voz = VozFalsa()
    c, card = await montar(ModeloFalso([dizer("Uma **resposta**. Veja https://a.b. Três. Quatro. Cinco. Seis."),
                                        dizer("Só texto.")]), voz=voz)
    await ate(lambda: c.saida.voz)
    c.frase("oi")
    await ate(lambda: len(voz.ditas) == 4)
    assert voz.ditas[0] == "Uma resposta." and not any("http" in d or "*" in d for d in voz.ditas)
    await ate(lambda: not c.maestro.atendimentos)
    assert ("janela", 15) not in voz.eventos     # ainda falando
    c.falando(False)
    await ate(lambda: ("janela", 15) in voz.eventos)
    assert c.estados.janela
    card.mandar(t="pedido", texto="oi")
    await ate(lambda: "Só texto." in card.texto())
    await asyncio.sleep(0.02)
    assert len(voz.ditas) == 4 and not c.estados.janela


async def test_falar_por_cima_interrompe_a_resposta(montar):
    voz = VozFalsa()
    c, card = await montar(ModeloFalso([dizer("palavra. " * 5000)]), voz=voz)
    await ate(lambda: c.saida.voz)
    c.frase("conta uma história")
    await ate(lambda: voz.ditas)
    c.interrompido()
    c.ativou()
    await ate(lambda: not c.maestro.atendimentos)
    assert ("calar", None) in voz.eventos and c.estados.atual == "ouvindo"
    assert "interrompido" in c.maestro.conversa.turnos[-1].msgs[-1].texto
    c.desistiu()
    assert c.estados.atual != "ouvindo"


async def test_servidor_fora_do_ar_e_nova_tentativa(montar):
    c, card = await montar(ModeloFalso([ServidorForaDoAr(), dizer("Agora foi."), ErroDoModelo("Falta memória")]))
    card.mandar(t="pedido", texto="oi")
    erro = await card.tipo("erro")
    assert erro["acao"] == "Tentar de novo"
    await card.tipo("estado", estado="erro")
    card.mandar(t="acao_erro")
    await ate(lambda: "Agora foi." in card.texto())
    card.mandar(t="pedido", texto="outra")
    await card.tipo("erro", texto="Falta memória")


async def test_chamada_mal_escrita_e_devolvida_e_depois_desiste(montar):
    ruim = Geracao(malformada=True)
    modelo = ModeloFalso([ruim, dizer("Certo."), ruim, ruim, ruim])
    c, card = await montar(modelo)
    for esperado in ("Certo.", "Não consegui"):
        card.mandar(t="pedido", texto="oi")
        await ate(lambda: esperado in card.texto())
        await ate(lambda: not c.maestro.atendimentos)


async def test_reinicio_mostra_tarefa_interrompida_e_mantem_mudo(montar, registro):
    _, executar = segurar()
    f = registro.fazer("lenta", executar=executar, demorada=True, descrever=lambda a: ("Instalar", "d"))
    c, card = await montar(ModeloFalso([chamar("lenta"), dizer("ok")]), [f])
    card.mandar(t="pedido", texto="instala")
    card.mandar(t="mudo", ligado=True)
    await ate(lambda: registro.rodou and c.estados.mudo)
    await c.encerrar()
    novo, card2 = await montar(ModeloFalso(), [f])
    card2.mandar(t="sincronizar")
    t = await card2.tipo("tarefa")
    assert (t["id"], t["titulo"], t["situacao"]) == ("t1", "Instalar", "interrompida")
    assert (await card2.tipo("estado"))["mudo"] is True
    assert len(registro.rodou) == 1         # não recomeça sozinha
    assert novo.gerente.criar("n", "n", [], externo=False, por_voz=False, urls=frozenset()).id == "t2"


async def test_historico_so_texto_privado_limitado_e_apagavel(montar, tmp_path, caplog):
    caplog.set_level("DEBUG")
    c, card = await montar(ModeloFalso([dizer("Resposta secreta.")]), historico={"limite_kb": 2})
    card.mandar(t="pedido", texto="pergunta secreta")
    await card.tipo("texto_fim")
    await ate(lambda: not c.maestro.atendimentos)
    arq = tmp_path / "e" / "historico.jsonl"
    assert [json.loads(x)["quem"] for x in arq.read_text().splitlines()] == ["pessoa", "sputnik"]
    assert stat.S_IMODE(arq.stat().st_mode) == 0o600
    assert "secreta" not in caplog.text
    for i in range(100):
        c.historico.anotar("pessoa", f"linha {i} " + "x" * 50)
    assert arq.stat().st_size <= 2048
    assert json.loads(arq.read_text().splitlines()[-1])["texto"].startswith("linha 99")
    card.mandar(t="apagar_historico")
    await card.tipo("feito")
    assert not arq.exists() and not c.maestro.conversa.turnos


async def test_contexto_nao_passa_do_limite(montar, registro):
    f = registro.fazer("ler", resultado=Resultado("x" * 5000))
    modelo = ModeloFalso([chamar("ler", n=1), chamar("ler", n=2), chamar("ler", n=3), dizer("Fim.")] * 3)
    c, card = await montar(modelo, [f], modelo={"contexto": 6000})
    for i in range(3):
        card.limpar()
        card.mandar(t="pedido", texto=f"pedido {i}")
        await card.tipo("texto_fim")
        await ate(lambda: not c.maestro.atendimentos)
    assert all(sum(len(m["content"]) for m in v[1:]) < c.maestro.conversa.limite + 500 for v in modelo.vistos)
    assert "pedido 2" in str(modelo.vistos[-1])


async def test_modulos_ausentes_nao_impedem_de_iniciar(montar, monkeypatch):
    import cerebro.app as app
    c, _ = await montar(ModeloFalso())

    def quebra(nome):
        raise ImportError(nome)
    monkeypatch.setattr(app.importlib, "import_module", quebra)
    nomes = {f.nome for f in await c._juntar_ferramentas()}
    assert nomes == {"copiados", "vigiar_preco", "tela_cheia", "navegar", "youtube"}        # as que já vêm no próprio cérebro


async def test_volume_aparece_no_card_sem_abrir_o_painel(montar, registro):
    voz = VozFalsa()

    async def midia(args, ctx):
        ctx.mostrar({"t": "volume", "de": 40, "para": 50, "mudo": False})
        ctx.mostrar({"t": "confirmar", "id": "falsa"})      # ferramenta não imita a confirmação
        return Resultado("Volume em 50%.")
    aumenta = chamar("midia", acao="aumentar_volume")
    c, card = await montar(ModeloFalso([aumenta, dizer("Pronto, 50%."), aumenta, dizer("Pronto, 50%.")]),
                           [registro.fazer("midia", executar=midia)], voz=voz)
    await ate(lambda: c.saida.voz)
    c.frase("aumenta o volume")
    await card.tipo("texto_fim")
    assert (await card.tipo("volume"))["para"] == 50 and voz.ditas == ["Pronto, 50%."]
    assert not [m for m in card.recebidas if m["t"] == "confirmar" or m.get("estado") == "respondendo"]
    card.limpar()
    card.mandar(t="pedido", texto="aumenta o volume")       # por escrito, responde por escrito
    await card.tipo("estado", estado="respondendo")
    card.limpar()
    card.mandar(t="sincronizar")
    await card.tipo("estado")
    assert "volume" not in [m["t"] for m in card.recebidas]


@pytest.mark.parametrize("mudo", [False, True])
async def test_cronometro(montar, mudo):
    voz = VozFalsa()
    c, card = await montar(ModeloFalso([chamar("cronometro", acao="iniciar", segundos=0.5), dizer("Contando.")]), voz=voz)
    await ate(lambda: c.saida.voz)
    card.mandar(t="pedido", texto="me avisa daqui a pouco")
    await card.tipo("relogio", situacao="rodando")
    card.mandar(t="parar_tudo")                             # não apaga cronômetro
    await card.tipo("feito")
    c.estados.mudar(mudo=mudo)
    await asyncio.sleep(0.02)
    card.limpar()
    card.mandar(t="sincronizar")
    await card.tipo("estado")
    assert [m["t"] for m in card.recebidas[:2]] == ["ola", "relogio"]
    await ate(lambda: "Acabou o tempo" in card.texto())
    await asyncio.sleep(0.02)
    assert bool(voz.ditas) is not mudo
    c.relogios._criar("", None)
    card.limpar()
    card.mandar(t="relogio", id=next(iter(c.relogios._itens)), acao="parar")
    await card.tipo("relogio", situacao="removido")


async def test_avisos_da_voz_nao_prendem_o_card(montar):
    voz = VozFalsa()
    c, card = await montar(ModeloFalso([dizer("Um."), dizer("Dois."), dizer("Três.")]), voz=voz)
    await ate(lambda: c.saida.voz)

    async def ate_a_janela():
        await ate(lambda: voz.ditas and not c.maestro.atendimentos)
        voz.ditas.clear()
        c.falando(False)
        await ate(lambda: c.estados.janela)
    c.frase("um")
    await ate_a_janela()
    c.desistiu()                            # a janela expirou
    assert not c.estados.janela and c.estados.atual == "respondendo"
    card.mandar(t="fechar")
    await card.tipo("estado", estado="repouso", janela=False)

    c.desistiu()                            # pediram para ouvir com o microfone desligado
    assert c.estados.atual == "repouso"

    c.frase("dois")
    await ate_a_janela()
    c.ativou()                              # começou a falar dentro da janela
    assert c.estados.atual == "ouvindo" and not c.estados.janela
    c.frase("três")
    await ate_a_janela()
    voz.eventos.clear()
    card.mandar(t="pedido", texto="escrevi")
    await ate(lambda: ("janela", 0) in voz.eventos)
    assert not c.estados.janela and not c.estados.ativo("ouvindo")

    c.ativou()
    await c.mudar_mudo(True)                # mudo no meio da escuta
    assert not c.estados.ativo("ouvindo")
