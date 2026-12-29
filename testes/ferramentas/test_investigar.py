from __future__ import annotations

import shutil

import pytest

from cerebro.contratos import ErroDeFerramenta
from cerebro.ferramentas.investigar import JULGAR, VAZIO, VIVOS, _primeiro_trecho, sem_segredos

caixa = pytest.mark.skipif(not shutil.which("bwrap"), reason="sem bubblewrap")


async def olhar(bancada, comando, **mais):
    return (await bancada.usar("investigar", {"contar": "vou ver", "comando": comando, **mais})).texto.replace("\n" + JULGAR, "")


@caixa
async def test_le_mas_nao_muda_nem_sai(bancada):
    nota = bancada.casa / "nota.txt"
    nota.write_text("um\ndois\ntres\n")
    assert await olhar(bancada, "cat nota.txt | grep -c o") == "1"
    for ruim in (f"echo x > {nota}", f"rm -f {nota}", "touch novo", f"python3 -c \"open('{nota}','w')\""):
        assert "Aqui só dá para olhar" in await olhar(bancada, ruim)
    assert nota.read_text() == "um\ndois\ntres\n" and not (bancada.casa / "novo").exists()
    assert await olhar(bancada, "grep nada nota.txt") == VAZIO
    # Sem rede, sem soquetes e sem os processos de fora.
    assert "fechado" in await olhar(bancada, "(exec 3<>/dev/tcp/127.0.0.1/11434) 2>&1 || echo fechado")
    assert await olhar(bancada, "ls -A /run") == VAZIO
    assert int((await olhar(bancada, "ls /proc | grep -c '^[0-9]'")).split()[0]) < 8


@caixa
async def test_pastas_de_segredo_ficam_vazias(bancada):
    (bancada.casa / ".ssh").mkdir()
    (bancada.casa / ".ssh/id").write_text("CHAVE")
    (bancada.casa / ".netrc").write_text("CHAVE")
    assert "chave" not in await olhar(bancada, "grep -rh CHAV . | tr A-Z a-z")
    with pytest.raises(ErroDeFerramenta):
        await olhar(bancada, "cat .netrc")
    (bancada.casa / "app.ini").write_text("db_password = superSecreta1\nporta = 80\n")
    r = await olhar(bancada, "cat app.ini")
    assert "superSecreta1" not in r and "porta = 80" in r


@pytest.mark.parametrize("texto, some", [
    ("API_KEY=abcdef123456", "abcdef123456"), ('"token": "abcdef123456"', "abcdef123456"),
    ("postgres://ana:minhasenha@host/db", "minhasenha"), ("Authorization: Bearer abcdefghijkl", "abcdefghijkl")])
def test_esconde_segredos(texto, some):
    assert some not in sem_segredos(texto)
    assert sem_segredos("o token expirou ontem: refaça") == "o token expirou ontem: refaça"


@pytest.mark.parametrize("linha, pode", [
    ("ps aux --sort=-%mem", True), ("ps -ef", True), ("ps auxe", False), ("ps -eo pid,environ", False), ("ps -eo pid,etime,cmd", True),
    ("systemctl --user status x", True), ("systemctl --failed", True), ("systemctl -t status restart x", False), ("systemctl list-units --failed", True),
    ("systemctl restart x", False), ("systemctl -H ana@casa status", False),
    ("journalctl -u x -n 50 --no-pager", True), ("journalctl --vacuum-time=1s", False), ("journalctl -f", False),
    ("docker ps -a", True), ("docker logs --tail 50 x", True), ("docker logs -f x", False), ("docker rm x", False), ("docker top x auxe", False),
    ("docker -H tcp://x ps", False), ("docker exec x sh", False), ("docker stats", False), ("docker stats --no-stream", True),
    ("hyprctl clients -j", True), ("hyprctl dispatch exit", False), ("hyprctl --batch x", False), ("hyprctl clients --batch x", False),
    ("ip addr", True), ("ip link set eth0 down", False), ("ip -br a", True), ("nmcli device status", True),
    ("nmcli connection delete x", False), ("nmcli -s connection show x", False), ("ss -tlnp", True), ("ss -K dst 1.1.1.1", False),
    ("pacman -Qs qt", True), ("pacman -Syu", False), ("pacman -R x", False), ("pacman -Q --root /x", False),
    ("wpctl status", True), ("wpctl set-mute 1 1", False), ("free -h", True)])
def test_lista_de_consultas(linha, pode):
    nome, *args = linha.split()
    assert bool(VIVOS[nome](args)) is pode


def test_separa_o_primeiro_comando():
    assert _primeiro_trecho("ps aux | grep 'a|b' | head") == ("ps aux ", " grep 'a|b' | head", False)
    assert _primeiro_trecho("ps aux; rm x")[2] and _primeiro_trecho("ps $(rm x)")[2] and _primeiro_trecho('ps "$(rm x)"')[2]
    assert _primeiro_trecho("docker ps --format '{{.Names}}'") == ("docker ps --format '{{.Names}}'", "", False)


@caixa
async def test_estado_vivo_passa_pela_caixa(bancada):
    assert await olhar(bancada, "uptime 2>/dev/null | wc -l") == "1"
    assert "sem ele, saiu isto" in await olhar(bancada, "uptime | grep zzz")
    for ruim in ("ps aux; touch x", "docker ps && rm x", "sudo ls", "systemctl stop x", "ps aux > x"):
        with pytest.raises(ErroDeFerramenta):
            await olhar(bancada, ruim)
