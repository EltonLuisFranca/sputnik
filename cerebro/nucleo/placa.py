"""Memória da placa de vídeo. A mesma placa desenha a tela: se o modelo ocupa tudo, o compositor
não consegue alocar nem uma janela e cai, levando a sessão junto. Aqui fica a folga que impede isso."""

from __future__ import annotations

from pathlib import Path

MB = 1 << 20


class Placa:
    def __init__(self, reserva_mb: int, raiz: Path = Path("/sys/class/drm")):
        self.reserva = reserva_mb
        # A maior: numa máquina com vídeo integrado, é a que o modelo usa.
        self._pasta = max((p.parent for p in raiz.glob("card[0-9]*/device/mem_info_vram_total")),
                          key=lambda p: _ler(p / "mem_info_vram_total") or 0, default=None)

    def livre(self) -> int | None:
        """Em MB. None: esta placa não conta (só as da AMD publicam aqui)."""
        if not self._pasta:
            return None
        total, usada = (_ler(self._pasta / f"mem_info_vram_{n}") for n in ("total", "used"))
        return None if total is None or usada is None else (total - usada) // MB

    def apertada(self) -> bool:
        livre = self.livre()
        return livre is not None and livre < self.reserva // 2

    def camadas(self, precisa_mb: int, total: int, dele_mb: int = 0) -> int | None:
        """Quantas camadas do modelo cabem sem mexer na folga. None: cabem todas. `dele_mb` é o que o
        próprio modelo já ocupa."""
        livre = self.livre()
        if livre is not None:
            livre += dele_mb
        if livre is None or not precisa_mb or not total or livre - self.reserva >= precisa_mb:
            return None
        return max(0, (livre - self.reserva) * total // precisa_mb)


def _ler(arquivo: Path) -> int | None:
    try:
        return int(arquivo.read_text())
    except (OSError, ValueError):
        return None
