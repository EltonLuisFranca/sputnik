"""Configuração em ~/.config/sputnik/config.toml. Tudo tem valor padrão; o arquivo é opcional."""

from __future__ import annotations

import copy
import logging
import os
import tomllib
from pathlib import Path
from typing import Any

log = logging.getLogger("sputnik.config")

PADRAO: dict[str, dict[str, Any]] = {
    "modelo": {
        "servidor": "http://127.0.0.1:11434",
        "nome": "huihui_ai/qwen3-vl-abliterated:8b-thinking",
        "contexto": 12288,            # num_ctx
        "folga_da_placa_mb": 1200,    # memória de vídeo que o modelo nunca ocupa: é a da tela; 0 desliga
        "manter_carregado": "30m",    # keep_alive; "0" descarrega logo após responder
        "aquecer": True,              # carrega o modelo ao iniciar e ao ouvir "Sputnik"
        "simultaneos": 1,             # pedidos ao mesmo tempo no servidor
        "temperatura": 0.3,
        "maximo_conversa": 2048,      # tokens de cada resposta (num_predict), com o raciocínio incluído
        "maximo_tarefas": 4096,
        "limite_s": 300,              # silêncio máximo do servidor, contando a carga do modelo
        # "ligado", "desligado" (think=false) ou "suprimido" (começa a resposta com um raciocínio vazio,
        # para modelos como o qwen3-vl, que ignoram think=false). Números em docs/bateria.md.
        "raciocinio_conversa": "suprimido",
        "raciocinio_tarefas": "ligado",
    },
    "voz": {                          # o resto desta seção é do módulo de voz
        "ativa": True,
        "janela_s": 15,               # continuação sem palavra de ativação; 0 desliga
    },
    "conversa": {
        "passos": 14,                 # investigar gasta um por comando
        "esquecer_apos_min": 30,      # parado por esse tempo, o próximo pedido começa do zero
        "frases_faladas": 4,
        "grupos": [],                 # vazio: todos
    },
    "tarefas": {
        "simultaneas": 4,
        "passos": 15,
        "limite_s": 300,
        "corte_resultado": 6000,      # caracteres de cada resultado de ferramenta
        "mostrar_prontas_s": 120,
    },
    "seguranca": {
        # Nomes de ferramentas de risco "muda" que dispensam confirmação (nunca `executar` nem
        # `usar_acao`, que servem para qualquer coisa). O modo de root não fica
        # aqui: vale só o que o sistema guarda, num arquivo que a conta do usuário não altera.
        "liberadas": [],
    },
    "memoria": {"ativa": True},       # os arquivos ficam em ~/.local/state/sputnik/memoria
    "historico": {"guardar": True, "limite_kb": 1024},
    "registro": {"nivel": "INFO"},
}


def pasta_config() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "sputnik"


def pasta_estado() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "sputnik"


def pasta_socket() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR")
    if not base:
        raise RuntimeError("XDG_RUNTIME_DIR não está definido: o cérebro precisa de uma sessão de usuário")
    return Path(base) / "sputnik"


def carregar(arquivo: Path | None = None) -> dict[str, dict[str, Any]]:
    """Padrões mais o arquivo do usuário. Arquivo inválido não impede de iniciar."""
    config = copy.deepcopy(PADRAO)
    arquivo = arquivo or pasta_config() / "config.toml"
    try:
        lido = tomllib.loads(arquivo.read_text("utf-8"))
    except FileNotFoundError:
        return config
    except (OSError, ValueError) as e:
        log.error("configuração ignorada, usando os padrões (%s)", type(e).__name__)
        return config
    for secao, valores in lido.items():
        if not isinstance(valores, dict):
            log.warning("chave solta ignorada na configuração: %s", secao)
            continue
        destino = config.setdefault(secao, {})
        for chave, valor in valores.items():
            padrao = PADRAO.get(secao, {}).get(chave)
            if padrao is not None and not _mesmo_tipo(valor, padrao):
                log.warning("valor de tipo errado ignorado: %s.%s", secao, chave)
                continue
            destino[chave] = valor
    return config


def _mesmo_tipo(valor: Any, padrao: Any) -> bool:
    if isinstance(padrao, bool) or isinstance(valor, bool):
        return isinstance(valor, bool) and isinstance(padrao, bool)
    if isinstance(padrao, (int, float)):
        return isinstance(valor, (int, float))
    return isinstance(valor, type(padrao))
