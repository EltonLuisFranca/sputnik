"""Baixa os modelos de voz e confere o sha256 de cada um.

    python -m cerebro.voz.baixar                  # o necessário
    python -m cerebro.voz.baixar whisper-turbo    # um conjunto específico
    python -m cerebro.voz.baixar --listar
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

_HF = "https://huggingface.co/{repo}/resolve/{rev}/{arquivo}"


@dataclass(frozen=True)
class Arquivo:
    destino: str
    url: str
    sha256: str


def _hf(repo: str, rev: str, arquivo: str, destino: str, sha256: str) -> Arquivo:
    return Arquivo(destino, _HF.format(repo=repo, rev=rev, arquivo=arquivo), sha256)


_PIPER = ("rhasspy/piper-voices", "b35e8d70c72a6e090b48d2886a80bce91d8a9593")
_FABER = "pt/pt_BR/faber/medium/pt_BR-faber-medium.onnx"
_SMALL = ("Systran/faster-whisper-small", "536b0662742c02347bc0e980a01041f333bce120")
_GGML = ("ggerganov/whisper.cpp", "5359861c739e955e79d9a303bcbc70fb988958b1")

CONJUNTOS: dict[str, tuple[Arquivo, ...]] = {
    "vad": (
        Arquivo(
            "silero_vad.onnx",
            "https://raw.githubusercontent.com/snakers4/silero-vad/"
            "63d4a2a7bfce8cd9bb39ed8fa0afcb5236d73e01/src/silero_vad/data/silero_vad.onnx",
            "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31",
        ),
    ),
    "ativacao": (
        Arquivo(
            "hey_jarvis.onnx",
            "https://github.com/livekit/livekit-wakeword/releases/download/v2.2.0/hey_jarvis.onnx",
            "8b554c50809888ac14f67fa21acc3bd85e58f5678ee4f2be5d0041f9a2e62843",
        ),
    ),
    "fala": (
        _hf(*_PIPER, _FABER, "pt_BR-faber-medium.onnx",
            "75e913eb463db0b6ac7ddf68d3e4c9ac19ace36dc3b710a81039b448352b8ffc"),
        _hf(*_PIPER, _FABER + ".json", "pt_BR-faber-medium.onnx.json",
            "6b6801319e5a70aa4d75c63343515f55d1cd671ecd1ac511586bc16216812261"),
    ),
    # Transcrição na CPU (faster-whisper).
    "whisper-small": (
        _hf(*_SMALL, "model.bin", "faster-whisper-small/model.bin",
            "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671"),
        _hf(*_SMALL, "config.json", "faster-whisper-small/config.json",
            "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828"),
        _hf(*_SMALL, "tokenizer.json", "faster-whisper-small/tokenizer.json",
            "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab"),
        _hf(*_SMALL, "vocabulary.txt", "faster-whisper-small/vocabulary.txt",
            "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913"),
    ),
    # Transcrição na placa de vídeo (whisper.cpp com Vulkan).
    "whisper-turbo": (
        _hf(*_GGML, "ggml-large-v3-turbo-q5_0.bin", "ggml-large-v3-turbo-q5_0.bin",
            "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2"),
    ),
}

PADRAO = ("vad", "ativacao", "fala", "whisper-small")


def pasta_dados() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "sputnik"


def pasta_modelos() -> Path:
    return pasta_dados() / "modelos"


def sha256(caminho: Path) -> str:
    with caminho.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def baixar(item: Arquivo, pasta: Path, avisar=print) -> None:
    """Só troca o arquivo final depois de conferir. Repetir não baixa de novo."""
    destino = pasta / item.destino
    if destino.exists() and sha256(destino) == item.sha256:
        avisar(f"já existe  {item.destino}")
        return
    destino.parent.mkdir(parents=True, exist_ok=True)
    provisorio = destino.with_name(destino.name + ".baixando")
    soma = hashlib.sha256()
    try:
        with (
            httpx.stream("GET", item.url, follow_redirects=True, timeout=60) as resposta,
            provisorio.open("wb") as saida,
        ):
            resposta.raise_for_status()
            for pedaco in resposta.iter_bytes(1 << 20):
                soma.update(pedaco)
                saida.write(pedaco)
        if soma.hexdigest() != item.sha256:
            raise ValueError(f"{item.destino}: o sha256 não confere, arquivo descartado")
        provisorio.replace(destino)
    finally:
        provisorio.unlink(missing_ok=True)
    avisar(f"baixado    {item.destino} ({destino.stat().st_size / 1e6:.0f} MB)")


def main() -> int:
    opcoes = argparse.ArgumentParser(description="Baixa os modelos de voz do Sputnik.")
    opcoes.add_argument("conjuntos", nargs="*", help=f"padrão: {' '.join(PADRAO)}")
    opcoes.add_argument("--listar", action="store_true")
    opcoes.add_argument("--pasta", type=Path, default=None)
    args = opcoes.parse_args()
    if args.listar:
        for nome, itens in CONJUNTOS.items():
            marca = "padrão" if nome in PADRAO else ""
            print(f"{nome:15} {marca:7} {', '.join(i.destino for i in itens)}")
        return 0
    if errados := set(args.conjuntos) - CONJUNTOS.keys():
        opcoes.error(f"conjunto desconhecido: {', '.join(sorted(errados))}")
    try:
        for nome in args.conjuntos or PADRAO:
            for item in CONJUNTOS[nome]:
                baixar(item, args.pasta or pasta_modelos())
    except (httpx.HTTPError, OSError, ValueError) as erro:
        print(f"Falhou: {erro}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
