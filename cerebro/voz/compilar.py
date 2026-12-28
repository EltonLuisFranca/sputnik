"""Compila o `whisper-server` do whisper.cpp com Vulkan, para transcrever na placa de vídeo.

    python -m cerebro.voz.compilar

Não instala nada no sistema: usa uma pasta temporária e deixa só o programa em
~/.local/share/sputnik/bin/. Precisa de git, cmake, compilador C++, glslc (shaderc) e dos cabeçalhos
do Vulkan. Leva alguns minutos. Sem ele, a transcrição usa a CPU.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .baixar import pasta_dados

REPOSITORIO = "https://github.com/ggml-org/whisper.cpp"
COMMIT = "96ec4d9823e9d0211944172da35f9f29134af990"  # v1.9.6


def main() -> int:
    opcoes = argparse.ArgumentParser(description="Compila o whisper-server com Vulkan.")
    opcoes.add_argument("--destino", type=Path, default=pasta_dados() / "bin" / "whisper-server")
    destino = opcoes.parse_args().destino
    if faltam := [p for p in ("git", "cmake", "c++", "glslc") if not shutil.which(p)]:
        print(f"Falta instalar: {', '.join(faltam)}", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="sputnik-whisper-") as pasta:
        fontes, obra = f"{pasta}/fontes", f"{pasta}/obra"
        nucleos = str(max(1, (os.cpu_count() or 2) - 2))
        passos = (
            ["git", "init", "-q", fontes],
            ["git", "-C", fontes, "fetch", "-q", "--depth", "1", REPOSITORIO, COMMIT],
            ["git", "-C", fontes, "checkout", "-q", "FETCH_HEAD"],
            ["cmake", "-S", fontes, "-B", obra, "-DGGML_VULKAN=1", "-DCMAKE_BUILD_TYPE=Release",
             "-DBUILD_SHARED_LIBS=OFF", "-DWHISPER_BUILD_TESTS=OFF"],
            ["nice", "cmake", "--build", obra, "-j", nucleos, "--target", "whisper-server"],
        )
        try:
            for passo in passos:
                subprocess.run(passo, check=True)
        except subprocess.CalledProcessError as erro:
            print(f"Falhou: {' '.join(erro.cmd[:3])}", file=sys.stderr)
            return 1
        destino.parent.mkdir(parents=True, exist_ok=True)
        provisorio = destino.with_name(destino.name + ".novo")
        shutil.copy2(f"{obra}/bin/whisper-server", provisorio)
        provisorio.replace(destino)
    print(f"Pronto: {destino}")
    print("O modelo é baixado com: python -m cerebro.voz.baixar whisper-turbo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
