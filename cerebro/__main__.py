"""python -m cerebro                     inicia o cérebro
python -m cerebro parar               para tudo: tarefas, confirmações, fala e microfone
python -m cerebro nova-conversa       esquece o assunto atual
python -m cerebro apagar-historico    apaga o histórico de conversa"""

from __future__ import annotations

import asyncio
import json
import logging
import socket
import sys

from cerebro import config as cfg
from cerebro.app import rodar
from cerebro.nucleo.servidor import JaRodando

ORDENS = {"parar": "parar_tudo", "nova-conversa": "nova_conversa", "apagar-historico": "apagar_historico"}


def mandar(tipo: str) -> bool:
    """Manda uma ordem ao cérebro que está rodando e espera ele cumprir."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(15)
        try:
            s.connect(str(cfg.pasta_socket() / "cerebro.sock"))
            s.sendall(json.dumps({"t": tipo}).encode() + b"\n")
            for linha in s.makefile("rb"):
                if json.loads(linha) == {"t": "feito", "de": tipo}:
                    return True
        except OSError:
            pass
    return False


def main() -> int:
    argumentos = sys.argv[1:]
    if argumentos:
        if len(argumentos) != 1 or argumentos[0] not in ORDENS:
            print(__doc__, file=sys.stderr)
            return 2
        feito = mandar(ORDENS[argumentos[0]])
        if not feito and argumentos[0] == "apagar-historico":
            (cfg.pasta_estado() / "historico.jsonl").unlink(missing_ok=True)
            feito = True
        print("Feito." if feito else "O cérebro não respondeu. Ele está rodando?")
        return 0 if feito else 1

    logging.basicConfig(format="%(levelname)s %(name)s: %(message)s")
    config = cfg.carregar()
    nivel = str(config["registro"]["nivel"]).upper()
    for nome in ("sputnik", "cerebro"):
        logging.getLogger(nome).setLevel(nivel if nivel in ("DEBUG", "INFO", "WARNING", "ERROR") else "INFO")
    # Estes registram endereços completos, com o que a pessoa pesquisou.
    for barulhento in ("httpx", "httpcore"):
        logging.getLogger(barulhento).setLevel(logging.WARNING)
    try:
        asyncio.run(rodar(config))
    except JaRodando as e:
        print(e, file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
