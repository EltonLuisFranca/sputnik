"""Imita o `claude -p` em stream-json, com as mensagens vistas na versão 2.1.318."""

import json
import os
import subprocess
import sys
import time

CENARIO = os.environ.get("FALSO_CENARIO", "simples")
SESSAO = "abcd1234-0000-4000-8000-000000000000"


def manda(**msg):
    print(json.dumps(msg), flush=True)


def recebe():
    return json.loads(sys.stdin.readline())


def usa(nome, mensagem="m1", **entrada):
    bloco = {"type": "tool_use", "id": "t", "name": nome, "input": entrada}
    manda(type="assistant", message={"id": mensagem, "content": [bloco]})


def pede(nome, **entrada):
    usa(nome, mensagem=f"p{time.monotonic()}", **entrada)
    manda(type="control_request", request_id="r1",
          request={"subtype": "can_use_tool", "tool_name": nome, "input": entrada})
    resposta = recebe()["response"]
    assert resposta["request_id"] == "r1"
    return resposta["response"]


def fim(texto, erro=False, **extra):
    manda(type="result", subtype="success", is_error=erro, result=texto, session_id=SESSAO, **extra)


def falha(texto, categoria, **extra):
    manda(type="assistant", error=categoria,
          message={"id": "e", "content": [{"type": "text", "text": texto}]})
    fim(texto, erro=True, **extra)
    sys.exit(1)


pedido = recebe()
with open(os.environ["FALSO_REGISTRO"], "a") as f:
    f.write(json.dumps({
        "claude": sys.argv[1:], "pasta": os.getcwd(), "pedido": pedido, "ambiente": dict(os.environ),
    }) + "\n")

if CENARIO == "cai":
    print("algo quebrou", file=sys.stderr)
    sys.exit(3)

manda(type="system", subtype="init", session_id=SESSAO,
      permissionMode="bypassPermissions" if CENARIO == "modo" else "default")

if CENARIO == "simples":
    for nome in ("a.txt", "b.txt", "c.txt"):
        usa("Read", file_path=f"/x/{nome}")
    fim("Tudo certo.")
elif CENARIO == "acao":
    nome, entrada = json.loads(os.environ["FALSO_ACAO"])
    resposta = pede(nome, **entrada)
    if resposta["behavior"] == "allow":
        assert resposta["updatedInput"] == entrada
    fim(resposta["behavior"] + ": " + resposta.get("message", ""))
elif CENARIO == "preso":
    # Como o Claude de verdade, abre o comando em outra sessão. Este ainda ignora o SIGTERM.
    subprocess.Popen(["/bin/sh", "-c", "trap '' TERM; while :; do sleep 0.2; done"],
                     start_new_session=True)
    time.sleep(60)
elif CENARIO == "sem_login":
    falha("Not logged in · Please run /login", "authentication_failed")
elif CENARIO == "limite":
    falha("You've hit your session limit · resets 3:45pm", "rate_limit")
elif CENARIO == "sem_rede":
    manda(type="system", subtype="api_retry", attempt=1, error_status=None, error="unknown")
    falha("API Error: Connection refused (ECONNREFUSED)", "server_error", api_error="connection_failed")
elif CENARIO == "longo":
    fim("x" * 100_000)
sys.stdin.read()
