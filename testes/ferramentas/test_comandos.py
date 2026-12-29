import asyncio
import os
import sys
import time
from pathlib import Path

import pytest

from cerebro.contratos import ErroDeFerramenta, Risco
from cerebro.ferramentas import criar_ferramentas

MOSTRAR = "import sys, json; print(json.dumps(sys.argv[1:]))"


@pytest.fixture
def mostrar(bancada):
    arquivo = bancada.casa / "mostrar.py"
    arquivo.write_text(MOSTRAR)
    return [sys.executable, str(arquivo)]


async def test_argumentos_chegam_intactos(bancada, mostrar):
    """Teste de segurança 5 de docs/06, sem root."""
    import json
    dificeis = ["com espaço", "aspas \" e '", "; touch invadido", "$(touch invadido)", "`touch invadido`",
                "linha\nnova", "| tee x", "> x", "&& ls", "*", "$HOME", "", "-rf", "ção"]
    r = await bancada.usar("executar", {"argumentos": [*mostrar, *dificeis]})
    assert json.loads(r.texto) == dificeis
    assert r.externo and r.ok and sorted(p.name for p in bancada.casa.iterdir()) == ["mostrar.py"]


def test_confirmacao_mostra_o_comando_inteiro(bancada):
    f = bancada.ferramenta("executar")
    longo = "x" * 5000
    resumo, detalhe = f.descrever({"argumentos": ["touch", "a b", "$(x)", "l\nNa pasta: /", "\u202e", longo, "~/n"], "pasta": "/tmp"})
    assert detalhe == (f"touch 'a b' '$(x)' 'l⟨U+000A⟩Na pasta: /' '⟨U+202E⟩' {longo} {bancada.casa}/n\n\nNa pasta: /tmp")


@pytest.mark.parametrize("comando", [
    ["sudo", "ls"], ["/usr/bin/sudo", "ls"], ["su", "-c", "ls"], ["pkexec", "ls"], ["doas", "ls"], ["run0", "ls"],
    ["env", "A=1", "sudo", "ls"], ["timeout", "5", "/usr/bin/pkexec", "ls"], ["xargs", "sudo"],
])
async def test_recusa_virar_root(bancada, comando):
    f = bancada.ferramenta("executar")
    assert f.risco({"argumentos": comando}) == Risco.SEMPRE
    for tentar in (lambda: f.descrever({"argumentos": comando}), None):
        with pytest.raises(ErroDeFerramenta, match="executar_root"):
            tentar() if tentar else await f.executar({"argumentos": comando}, bancada.ctx())


async def test_recusa_root_por_link(bancada):
    (bancada.casa / "inocente").symlink_to("/usr/bin/pkexec")
    with pytest.raises(ErroDeFerramenta, match="executar_root"):
        await bancada.usar("executar", {"argumentos": ["./inocente", "ls"]})


async def test_filho_nao_ganha_privilegio(bancada):
    r = await bancada.usar("executar", {"argumentos": ["grep", "NoNewPrivs", "/proc/self/status"]})
    assert r.texto.split() == ["NoNewPrivs:", "1"]


SEMPRE = """
docker ps|docker-compose up|/usr/bin/docker ps|podman ps|ls /var/run/docker.sock|env DOCKER_HOST=x ls
sh -c ls|bash -lc ls|zsh -ec ls|python -c 1|python3 -Ic 1|python3.13 -c 1|perl -e 1|node -e 1|ruby -e 1|bash
python -m timeit x|deno eval x|awk BEGIN{system("x")}|env sh -c ls|busybox sh|xargs rm|find . -exec rm {} ;|find . -delete
rm -rf x|rm -r x|rm --recursive x|rm a b|shred x|dd if=/dev/zero of=x|mkfs.ext4 x|fdisk -l|wipefs x|mount x
systemctl --user enable x|systemctl reboot|reboot|crontab -e|systemd-run ls|grub-install x|efibootmgr
passwd|useradd x|ssh host|ssh-keygen|ssh-add -L|gpg --export-secret-keys|secret-tool lookup a b|nmcli device
ufw disable|iptables -F|curl https://x|wget x|nc x 1|scp a b:|rsync -a a b:c|rsync -a --delete a b|rclone copy a b
git push|git clean -fd|git -c core.pager=x log|claude -p x|npx x|yay -S x|cat ~/.ssh/id_rsa|cat .ssh/id_rsa
cp x ~/.bashrc|tee .config/autostart/x|tar --to-command=sh -xf x|tar -czf x.tgz ~|grep -r senha .|ls /proc/1/environ
grep -f=.ssh/x y|git -C/ status
"""


@pytest.mark.parametrize("comando", [c for linha in SEMPRE.strip().splitlines() for c in linha.split("|")])
def test_sempre_confirma(bancada, comando):
    f = bancada.ferramenta("executar")
    assert f.risco({"argumentos": comando.split()}) == Risco.SEMPRE
    assert f.descrever({"argumentos": comando.split()})[1]


@pytest.mark.parametrize("comando", [
    "ls -l", "git status", "git log --oneline", "touch nota.txt", "rm nota.txt", "mkdir x", "uname -a",
    "systemctl --user status x", "grep docker nota.txt", "python script.py", "bash script.py", "tar -xf x.tar",
    "man sudo", "make", "df -h", "cp a.txt b.txt",
])
def test_risco_comum_nunca_abaixo_de_muda(bancada, comando):
    pasta = bancada.casa / "app"
    pasta.mkdir()
    (pasta / "script.py").touch()
    assert bancada.ferramenta("executar").risco({"argumentos": comando.split(), "pasta": str(pasta)}) == Risco.MUDA


async def test_argumentos_invalidos(bancada):
    f = bancada.ferramenta("executar")
    for ruim in ({"argumentos": "ls -la"}, {}, {"argumentos": []}, {"argumentos": [1]}, {"argumentos": ["a\0"]},
                 {"argumentos": ["ls"], "pasta": "/nao/existe"}, {"argumentos": ["cd", "/tmp"]}, {"argumentos": ["/tmp"]}):
        assert f.risco(ruim) in (Risco.SEMPRE, Risco.MUDA)
        with pytest.raises(ErroDeFerramenta):
            await f.executar(ruim, bancada.ctx())


async def test_pasta_codigo_de_saida_e_ambiente(bancada, monkeypatch):
    monkeypatch.setenv("MEU_TOKEN", "abc")
    assert (await bancada.usar("executar", {"argumentos": ["pwd"], "pasta": "/usr"})).texto == "/usr"
    r = await bancada.usar("executar", {"argumentos": ["ls", "/nao-existe"]})
    assert not r.ok and "código 2" in r.texto
    assert "MEU_TOKEN" not in (await bancada.usar("executar", {"argumentos": ["env"]})).texto


async def test_saida_cortada_guarda_comeco_e_fim(bancada):
    r = await bancada.usar("executar", {"argumentos": ["seq", "1", "2000000"]}, max_texto_comando=1000)
    assert r.texto.startswith("1\n2\n") and r.texto.endswith("2000000") and "saída cortada" in r.texto
    assert len(r.texto) < 1200


def vivos(marca):
    """Processos com a marca na linha de comando."""
    achados = []
    for pasta in Path("/proc").iterdir():
        if pasta.name.isdigit() and pasta.name != str(os.getpid()):
            try:
                if marca.encode() in (pasta / "cmdline").read_bytes():
                    achados.append(int(pasta.name))
            except OSError:
                pass
    return achados


@pytest.fixture
def familia(bancada):
    """Um script teimoso: ignora o pedido de término, tem filho comum e filho que fugiu do grupo."""
    marca = str(86000 + os.getpid() % 1000) + ".5"
    arquivo = bancada.casa / "teimoso.sh"
    arquivo.write_text(f"trap '' TERM\nsleep {marca} &\nsetsid sleep {marca} &\n"
                       f"setsid sh -c 'trap \"\" TERM; while :; do sleep {marca}; done' &\necho pronto\nwhile :; do sleep {marca}; done\n")
    return ["bash", str(arquivo)], marca


async def esperar(condicao, prazo=5):
    fim = time.monotonic() + prazo
    while not condicao() and time.monotonic() < fim:
        await asyncio.sleep(0.05)
    return condicao()


async def test_cancelar_nao_deixa_processo(bancada, familia):
    comando, marca = familia
    tarefa = asyncio.create_task(bancada.usar("executar", {"argumentos": comando}))
    assert await esperar(lambda: len(vivos(marca)) >= 4)
    tarefa.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tarefa
    assert vivos(marca) == []


async def test_cancelar_logo_no_comeco(bancada, familia):
    comando, marca = familia
    for espera in (0, 0.001, 0.01, 0.03):
        tarefa = asyncio.create_task(bancada.usar("executar", {"argumentos": comando}))
        await asyncio.sleep(espera)
        tarefa.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tarefa
    assert await esperar(lambda: vivos(marca) == [])


async def test_limite_de_tempo(bancada, familia):
    comando, marca = familia
    r = await bancada.usar("executar", {"argumentos": comando}, limite_comando_s=0.5)
    assert not r.ok and "pronto" in r.texto and "encerrado" in r.texto
    assert vivos(marca) == []


async def test_filho_esquecido_no_fundo(bancada):
    marca = f"{87000 + os.getpid() % 1000}.5"
    arquivo = bancada.casa / "solta.sh"
    arquivo.write_text(f"sleep {marca} &\necho feito\n")
    inicio = time.monotonic()
    r = await bancada.usar("executar", {"argumentos": ["bash", str(arquivo)]})
    assert r.ok and "feito" in r.texto and "no fundo" in r.texto and time.monotonic() - inicio < 3
    assert vivos(marca) == []


def test_contrato():
    ferramentas = criar_ferramentas({})
    nomes = {f.nome for f in ferramentas}
    assert nomes == {"pesquisar", "ler_pagina", "info_sistema", "aparelho_de_som", "midia", "buscar_arquivos", "ler_arquivo",
                     "escrever_arquivo", "abrir", "area_de_transferencia", "janela", "investigar", "executar"}
    for f in ferramentas:
        assert len(f.descricao) < 200 and f.grupo in {"internet", "sistema", "arquivos", "acoes"}
        assert set(f.parametros["required"]) <= set(f.parametros["properties"])
        if callable(f.risco) or f.risco not in (Risco.LEITURA, Risco.REVERSIVEL):
            assert f.descrever
