"""Erros que quem usa as conexões precisa distinguir."""

from cerebro.contratos import ErroDeFerramenta


class ErroDoServidor(ErroDeFerramenta):
    """O servidor respondeu, e recusou. Falha de rede não entra aqui."""
