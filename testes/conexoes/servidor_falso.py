"""Servidor MCP falso em 127.0.0.1, nas duas gerações do protocolo."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "chave-de-teste"


def acao(nome, descricao, campos=None, obrigatorios=(), **anotacoes):
    return {
        "name": nome, "description": descricao, "annotations": anotacoes,
        "inputSchema": {"type": "object", "properties": campos or {}, "required": list(obrigatorios)},
    }


ACOES = [
    acao("loja_list-products", "Lista os produtos cadastrados.",
         {"page": {"type": "integer", "minimum": 1}}, readOnlyHint=True),
    acao("loja_create-order", "Cria um pedido para um cliente.",
         {"customer_id": {"type": "integer", "description": "Código do cliente"},
          "status": {"enum": ["novo", "pago"], "type": "string"},
          "day": {"type": "string", "format": "date"},
          "region": {"type": "string", "x-mcp-header": "Region"}},
         ["customer_id"], readOnlyHint=False),
    acao("loja_delete-order", "Apaga um pedido.", {"id": {"type": "integer"}}, ["id"]),
    acao("loja_reset-stock", "Zera o estoque.", destructiveHint=True),
    acao("loja_sync", "Sincroniza com o fornecedor."),
] + [acao(f"loja_get-report-{i}", f"Relatório número {i}.", readOnlyHint=True) for i in range(40)]


class Falso:
    def __init__(self, geracao="nova"):
        self.geracao = geracao
        self.pedidos = []          # (método, corpo, cabeçalhos)
        self.sessao = "s1"
        self.sse = False
        self.defeito = None        # função(corpo) -> bool: o pedido é recebido e a conexão cai
        self.resultado = {"content": [{"type": "text", "text": '{\n  "ok": true\n}'}]}
        self.atraso = 0.0
        falso = self

        class Pedido(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_POST(self):
                corpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                falso.pedidos.append((corpo["method"], corpo, dict(self.headers)))
                falso._atender(self, corpo)

        class Servidor(ThreadingHTTPServer):
            def handle_error(self, *_):  # o cliente desiste de propósito em alguns testes
                pass

        self._http = Servidor(("127.0.0.1", 0), Pedido)
        self._http.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._http.server_port}/mcp"
        threading.Thread(target=self._http.serve_forever, daemon=True).start()

    def fechar(self):
        self._http.shutdown()
        self._http.server_close()

    def metodos(self):
        return [m for m, _, _ in self.pedidos]

    def _atender(self, r, corpo):
        metodo, id_ = corpo["method"], corpo.get("id")
        if r.headers.get("Authorization") != f"Bearer {TOKEN}":
            return self._responder(r, 401, {})
        if self.defeito and self.defeito(corpo):
            r.close_connection = True
            return r.connection.close()
        time.sleep(self.atraso if metodo == "tools/call" else 0)

        def erro(http, codigo, texto, **dados):
            self._responder(r, http, {"jsonrpc": "2.0", "id": id_,
                                      "error": {"code": codigo, "message": texto, **dados}})

        if self.geracao == "nova":
            meta = corpo["params"].get("_meta", {})
            if meta.get("io.modelcontextprotocol/protocolVersion") != r.headers["MCP-Protocol-Version"]:
                return erro(400, -32020, "versão divergente")
            if r.headers["Mcp-Method"] != metodo:
                return erro(400, -32020, "método divergente")
        elif metodo == "server/discover":
            return erro(400, -32000, "Server not initialized")
        elif metodo not in ("initialize",) and r.headers.get("Mcp-Session-Id") != self.sessao:
            return erro(404, -32001, "Session not found")

        info = {"instructions": "Use `loja_list-products` antes de vender. Nunca invente códigos.\n\n"
                "Texto longo que não interessa. " + "bla " * 500}
        if metodo == "server/discover":
            resultado = {"resultType": "complete", "supportedVersions": ["2026-07-28"], **info}
        elif metodo == "initialize":
            resultado = {"protocolVersion": "2025-06-18", "capabilities": {}, **info}
        elif metodo == "notifications/initialized":
            return self._responder(r, 202, None)
        elif metodo == "tools/list":
            inicio = int(corpo["params"].get("cursor") or 0)
            resultado = {"tools": ACOES[inicio:inicio + 20]}
            if inicio + 20 < len(ACOES):
                resultado["nextCursor"] = str(inicio + 20)
        else:
            resultado = self.resultado
        if "error" in resultado:
            return erro(200, -32602, resultado["error"])
        self._responder(r, 200, {"jsonrpc": "2.0", "id": id_, "result": resultado},
                        sessao=self.sessao if metodo == "initialize" else None)

    def _responder(self, r, codigo, corpo, sessao=None):
        dados = b"" if corpo is None else json.dumps(corpo).encode()
        if self.sse and corpo and codigo == 200:
            aviso = b'data: {"jsonrpc":"2.0","method":"notifications/progress","params":{}}\r\n\r\n'
            dados = b": oi\r\n\r\n" + aviso + b"event: message\r\ndata: " + dados + b"\r\n\r\n"
        r.send_response(codigo)
        r.send_header("Content-Type", "text/event-stream" if self.sse else "application/json")
        r.send_header("Content-Length", str(len(dados)))
        if sessao:
            r.send_header("Mcp-Session-Id", sessao)
        r.end_headers()
        r.wfile.write(dados)
