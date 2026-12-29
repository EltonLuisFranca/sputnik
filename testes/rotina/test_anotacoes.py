import pytest

from cerebro.anotacoes import Anotacoes
from cerebro.contratos import Contexto, ErroDeFerramenta

SECAO = {"servidor": "x", "projeto": "Sputnik", "projetos": "p", "lista": "l", "ler": "g", "escrever": "u"}


class Servidor:
    def __init__(self):
        self.projetos, self.nota = [{"id": 1, "name": "Outro"}], None

    async def ler(self, _, acao, args):
        if acao == "p":
            return {"projects": self.projetos}
        assert args["project_id"] == 7
        if acao == "l":
            return {"notes": [] if self.nota is None else [{"id": 3, "is_main": True}]}
        return {"note": {"id": args["note_id"], "content": self.nota}}

    async def escrever(self, _, acao, args):
        assert args["project_id"] == 7
        self.nota = args["content"] if args["mode"] == "replace" else "\n".join(filter(None, [self.nota, args["content"]]))
        return {}


async def test_anota_consulta_e_apaga():
    s, sim = Servidor(), [False]
    a = Anotacoes(SECAO, s.ler, s.escrever)

    async def confirmar(_):
        return sim[0]
    ctx = Contexto(False, confirmar, lambda *_: None)

    async def usar(acao, texto=""):
        return (await a._usar({"acao": acao, "texto": texto}, ctx)).texto
    with pytest.raises(ErroDeFerramenta, match="falta criar um projeto"):
        await usar("anotar", "gosto de café sem açúcar")
    s.projetos.append({"id": 7, "name": "sputnik"})     # criado depois: passa a valer sem reiniciar
    assert "nada anotado" in await usar("consultar")
    await usar("anotar", "gosto de café sem açúcar")
    await usar("anotar", "o carro vence a revisão em março")
    for segredo in ("a senha do wifi é gato", "guarda Xk9#mPq2vL"):
        with pytest.raises(ErroDeFerramenta, match="Nada foi anotado"):
            await usar("anotar", segredo)
    assert "café" in await usar("consultar", "café") and s.nota.count("\n") == 1
    with pytest.raises(ErroDeFerramenta, match="Nada foi apagado"):
        await usar("apagar", "revisão do carro")
    sim[0] = True
    await usar("apagar", "revisão do carro")
    assert "carro" not in s.nota and "café" in s.nota
