import pytest

from cerebro.anotacoes import Anotacoes
from cerebro.conexoes.erros import ErroDoServidor
from cerebro.contratos import Contexto, ErroDeFerramenta

SECAO = {"servidor": "x", "nota": "Sputnik", "lista": "l", "ler": "g", "criar": "c", "escrever": "u"}


class Servidor:
    def __init__(self):
        self.notas = {1: ["Sputnik de outro", "x", True], 2: ["Sputnik", "x", False]}      # título, texto, é minha

    async def ler(self, _, acao, args):
        if acao == "l":
            return {"notes": [{"id": i, "title": t, "is_mine": minha} for i, (t, _, minha) in self.notas.items()]}
        return {"note": {"content": self._nota(args)[1]}}

    def _nota(self, args):
        if args["note_id"] not in self.notas:
            raise ErroDoServidor("não encontrada")
        return self.notas[args["note_id"]]

    async def escrever(self, _, acao, args):
        if acao == "c":
            novo = max(self.notas) + 1
            self.notas[novo] = [args["title"], args["content"], True]
            return {"note": {"id": novo}}
        n = self._nota(args)
        n[1] = args["content"] if args["mode"] == "replace" else n[1] + "\n" + args["content"]
        return {}


async def test_anota_consulta_e_apaga(tmp_path):
    s, sim = Servidor(), [False]

    def novo():
        return Anotacoes(SECAO, s.ler, s.escrever, tmp_path / "a.json")
    a = novo()

    async def confirmar(_):
        return sim[0]
    ctx = Contexto(False, confirmar, lambda *_: None)

    async def usar(acao, texto=""):
        return (await a._usar({"acao": acao, "texto": texto}, ctx)).texto
    assert "nada anotado" in await usar("consultar")
    await usar("anotar", "gosto de café sem açúcar")
    await usar("anotar", "o carro vence a revisão em março")
    assert list(s.notas) == [1, 2, 3] and s.notas[2][1] == "x"      # criou a dele, sem tocar nas outras
    for segredo in ("a senha do wifi é gato", "guarda Xk9#mPq2vL"):
        with pytest.raises(ErroDeFerramenta, match="Nada foi anotado"):
            await usar("anotar", segredo)
    a = novo()                                                      # reiniciou: continua na mesma nota
    assert "café" in await usar("consultar", "café") and s.notas[3][1].count("\n") == 1
    with pytest.raises(ErroDeFerramenta, match="Nada foi apagado"):
        await usar("apagar", "revisão do carro")
    sim[0] = True
    await usar("apagar", "revisão do carro")
    assert "carro" not in s.notas[3][1] and "café" in s.notas[3][1]
    del s.notas[3]                                                  # apagada na tela: cria outra
    await usar("anotar", "recomeço")
    assert "recomeço" in s.notas[max(s.notas)][1] and s.notas[max(s.notas)][2]
