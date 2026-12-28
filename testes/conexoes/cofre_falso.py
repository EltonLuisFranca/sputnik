"""Imita o `secret-tool`: guarda em arquivos e registra os argumentos recebidos."""

import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["FALSO_REGISTRO"], "a") as f:
    f.write(json.dumps({"secret-tool": args}) + "\n")
if os.environ.get("FALSO_COFRE_QUEBRADO"):
    sys.exit(1)
arquivo = Path(os.environ["FALSO_COFRE"]) / args[-1]
if args[0] == "store":
    arquivo.parent.mkdir(exist_ok=True)
    arquivo.write_text(sys.stdin.read())
elif args[0] == "lookup":
    if not arquivo.exists():
        sys.exit(1)
    print(arquivo.read_text(), end="")
elif args[0] == "clear":
    arquivo.unlink(missing_ok=True)
