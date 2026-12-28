"""Cancelamento de eco do PipeWire, carregado num processo próprio.

O módulo roda num `pipewire -c` do Sputnik e desaparece com ele: nada muda na configuração do
usuário nem na saída padrão. Em `monitor.mode` ele tira do microfone tudo o que sai pelas caixas.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
import time
from pathlib import Path

from .processo import abrir, matar

log = logging.getLogger(__name__)

FONTE = "sputnik_sem_eco"

_CONFIGURACAO = """\
# Gerado pelo Sputnik. Vale só para o processo dele.
context.properties = {{ log.level = 0 }}
context.spa-libs = {{
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}}
context.modules = [
    {{ name = libpipewire-module-rt args = {{ nice.level = -11 }} flags = [ ifexists nofail ] }}
    {{ name = libpipewire-module-protocol-native }}
    {{ name = libpipewire-module-client-node }}
    {{ name = libpipewire-module-adapter }}
    {{ name = libpipewire-module-echo-cancel
        args = {{
            library.name = aec/libspa-aec-webrtc
            monitor.mode = true
            audio.rate = 48000
            audio.channels = 1
            audio.position = [ MONO ]
            capture.props = {{
                node.name = "sputnik_eco_microfone"
                media.name = "Sputnik ouvindo"
                node.passive = true
                {microfone}
            }}
            sink.props = {{
                node.name = "sputnik_eco_saida"
                node.passive = true
                {saida}
            }}
            source.props = {{
                node.name = "{fonte}"
                node.description = "Sputnik (sem eco)"
                # Nunca vira o microfone padrão de outros programas.
                priority.session = 0
                priority.driver = 0
            }}
        }}
    }}
]
"""


def _alvo(nome: str, exigir: bool) -> str:
    if not nome:
        return ""
    texto = f"target.object = {json.dumps(nome)}"
    return texto + (" node.dont-fallback = true node.dont-move = true" if exigir else "")


class CancelamentoDeEco:
    def __init__(self, microfone: str = "", saida: str = "", exigir_saida: bool = False) -> None:
        # Quem escolheu um microfone não quer ser ouvido por outro quando ele some.
        self._texto = _CONFIGURACAO.format(
            microfone=_alvo(microfone, True), saida=_alvo(saida, exigir_saida), fonte=FONTE
        )
        self._processo: subprocess.Popen[bytes] | None = None
        self._arquivo: Path | None = None
        self.falhas = 0  # seguidas; quem captura também conta as dele

    def ligar(self) -> bool:
        """Devolve se dá para ouvir por FONTE. Chame da thread de captura, que dura tanto quanto
        o processo. Depois de três falhas, desiste."""
        if self._processo and self._processo.poll() is None and _existe(FONTE):
            return True
        self.desligar()
        if self.falhas >= 3:
            return False
        try:
            pasta = Path(os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()) / "sputnik"
            pasta.mkdir(mode=0o700, exist_ok=True)
            self._arquivo = pasta / f"eco-{os.getpid()}.conf"
            self._arquivo.write_text(self._texto)
            self._processo = abrir(
                ["pipewire", "-c", str(self._arquivo)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            limite = time.monotonic() + 3
            while time.monotonic() < limite and self._processo.poll() is None:
                if _existe(FONTE):
                    return True
                time.sleep(0.05)
        except OSError as erro:
            log.warning("cancelamento de eco: %s", erro)
        self.falhas += 1
        log.warning("cancelamento de eco não abriu (%d de 3)", self.falhas)
        self.desligar()
        return False

    def desligar(self) -> None:
        if self._processo:
            matar(self._processo, gentil=True)
            self._processo = None
        if self._arquivo:
            self._arquivo.unlink(missing_ok=True)
            self._arquivo = None


def _objetos() -> list[dict]:
    try:
        saida = subprocess.run(["pw-dump"], capture_output=True, timeout=5, check=True).stdout
        return json.loads(saida)
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def _existe(nome: str) -> bool:
    return any(_propriedade(o, "node.name") == nome for o in _objetos())


def _propriedade(objeto: dict, chave: str) -> object:
    return ((objeto.get("info") or {}).get("props") or {}).get(chave)


def origens(nome: str) -> set[str]:
    """Nomes dos nós ligados à entrada do nó `nome`. Serve para conferir de onde vem o som."""
    objetos = _objetos()
    nomes = {o["id"]: _propriedade(o, "node.name") for o in objetos
             if o.get("type") == "PipeWire:Interface:Node"}
    return {
        str(nomes.get(o["info"]["output-node-id"]))
        for o in objetos
        if o.get("type") == "PipeWire:Interface:Link"
        and nomes.get(o["info"]["input-node-id"]) == nome
    }
