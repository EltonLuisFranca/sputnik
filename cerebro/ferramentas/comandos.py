"""Roda comandos como usuário comum e calcula o risco de cada um.

A classificação ajuda a decidir quando não dá para liberar uma ação, mas não é a barreira: todo
comando confirma, e `no-new-privs` impede que qualquer filho vire root por sudo, su ou pkexec.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
from pathlib import Path
from typing import Any

from cerebro.contratos import Contexto, ErroDeFerramenta, Ferramenta, Resultado, Risco

from .caminhos import casa, e_segredo, e_sensivel, resolver
from .comum import objeto, texto, visivel
from .processos import rodar

ROOT = {"sudo", "sudo-rs", "sudoedit", "su", "su-rs", "pkexec", "doas", "run0", "runuser", "gksu",
        "gksudo", "kdesu", "kdesudo", "lxqt-sudo"}

_SEMPRE: dict[str, set[str]] = {
    "contêiner, que equivale a root": {
        "docker", "docker-compose", "dockerd", "docker-credential-secretservice", "podman",
        "podman-compose", "podman-remote", "nerdctl", "ctr", "crictl", "buildah", "skopeo",
        "lazydocker", "distrobox", "toolbox", "dive", "containerd", "runc", "crun", "minikube",
        "kind", "k3d", "act", "devcontainer"},
    "formata ou altera disco": {
        "dd", "fdisk", "sfdisk", "cfdisk", "gdisk", "sgdisk", "cgdisk", "parted", "gparted",
        "partprobe", "wipefs", "blkdiscard", "cryptsetup", "mkswap", "swapon", "swapoff", "btrfs",
        "zfs", "zpool", "mdadm", "mount", "umount", "losetup", "udisksctl", "tune2fs", "resize2fs",
        "hdparm", "nvme", "badblocks", "lvm", "pvremove", "vgremove", "lvremove"},
    "apaga dados sem volta": {"shred", "wipe", "srm", "truncate", "bleachbit"},
    "mexe em inicialização, serviços ou energia": {
        "efibootmgr", "bootctl", "mkinitcpio", "dracut", "kernel-install", "refind-install",
        "crontab", "at", "batch", "systemd-run", "loginctl", "shutdown", "reboot", "poweroff",
        "halt", "init", "telinit", "modprobe", "insmod", "rmmod", "sysctl", "dconf", "gsettings"},
    "mexe em usuários, senhas ou acesso remoto": {
        "useradd", "userdel", "usermod", "groupadd", "groupdel", "groupmod", "gpasswd", "passwd",
        "chpasswd", "chsh", "chfn", "visudo", "vipw", "newgrp", "sg", "ssh", "sshd", "ssh-keygen",
        "ssh-copy-id", "ssh-add", "ssh-agent", "sshpass", "autossh", "sshfs", "mosh", "tailscale",
        "cloudflared", "ngrok", "wg", "wg-quick", "openvpn", "wayvnc", "x11vnc", "vncserver", "xrdp",
        "rustdesk", "anydesk", "teamviewer", "ttyd", "nmcli", "secret-tool", "pass", "gopass", "gpg",
        "gpg2", "bw", "op", "keepassxc-cli", "keyctl", "kwallet-query"},
    "desliga proteções": {
        "ufw", "firewall-cmd", "iptables", "ip6tables", "nft", "setenforce", "aa-disable",
        "aa-teardown", "aa-complain", "apparmor_parser", "auditctl", "setfacl", "setcap"},
    "pode enviar dados para fora": {
        "curl", "wget", "wget2", "aria2c", "http", "https", "httpie", "xh", "curlie", "nc", "ncat",
        "netcat", "socat", "telnet", "ftp", "lftp", "tftp", "scp", "sftp", "rclone", "restic", "mail",
        "mailx", "sendmail", "msmtp", "mutt", "neomutt", "aws", "gcloud", "az", "gsutil", "s3cmd",
        "kubectl", "helm", "gh", "glab", "twine", "kdeconnect-cli", "croc", "wormhole",
        "magic-wormhole", "syncthing", "telegram-cli", "claude", "codex", "gemini", "opencode"},
    "baixa e executa programa de terceiros": {
        "npx", "pnpx", "bunx", "uvx", "pipx", "yay", "paru", "makepkg", "pikaur", "trizen"},
    "executa outro comando": {
        "env", "nice", "ionice", "chrt", "taskset", "nohup", "timeout", "setsid", "stdbuf", "time",
        "xargs", "parallel", "watch", "flock", "script", "strace", "ltrace", "gdb", "lldb", "perf",
        "unshare", "nsenter", "setpriv", "capsh", "chroot", "bwrap", "firejail", "fakeroot", "proot",
        "uwsm", "uwsm-app", "dbus-run-session", "dbus-send", "gdbus", "busctl", "hyprctl", "swaymsg",
        "tmux", "screen", "expect", "entr", "watchexec", "hyperfine", "command", "exec", "eval",
        "busybox", "toybox", "ld.so", "gtk-launch", "xdg-open", "gio", "wl-paste", "xclip", "xsel"},
    "roda código em linha": {
        "awk", "gawk", "mawk", "nawk", "vi", "vim", "nvim", "ex", "ed", "emacs", "osascript",
        "sqlite3", "m4"},
}
_MOTIVO = {programa: motivo for motivo, programas in _SEMPRE.items() for programa in programas}

_INTERPRETADOR = re.compile(
    r"(?:ba|z|da|fi|k|mk|a|c|tc|nu|r)?sh|(?:python|pypy|perl|ruby|lua|luajit|tclsh|php|node|nodejs|"
    r"ts-node|tsx|deno|bun|Rscript|R|julia|guile|racket|elixir|erl|ghci|irb|groovy|scala|pwsh)[\d.]*t?")
_MARCAS_DE_CONTEINER = {"docker.sock", "podman.sock", "containerd.sock", "DOCKER_HOST"}
_SYSTEMCTL_LEITURA = {"status", "show", "cat", "list-units", "list-timers", "list-unit-files",
                      "list-sockets", "list-dependencies", "is-active", "is-enabled", "is-failed"}
_GIT_PERIGO = {"push", "clean", "reset", "filter-branch", "filter-repo", "send-email", "gc", "config",
               "daemon", "submodule", "bisect", "rebase", "credential"}


def _nomes(argumento: str, pasta: Path) -> set[str]:
    """O nome chamado e o do arquivo real, para um link com outro nome não enganar."""
    achado = str(pasta / argumento) if "/" in argumento else shutil.which(argumento)
    return {Path(argumento).name, Path(os.path.realpath(achado)).name if achado else ""} - {""}


def _curtas(args: list[str], letras: str) -> bool:
    """Há opção curta com uma destas letras, mesmo agrupada (-rf)?"""
    return any(re.fullmatch(r"-[A-Za-z]+", a) and set(a) & set(letras) for a in args)


def _longas(args: list[str], *inicios: str) -> bool:
    return any(a.startswith(inicios) for a in args)


def _toca_sensivel(args: list[str], pasta: Path) -> str | None:
    """Algum argumento aponta para segredo, configuração pessoal ou para a casa inteira?"""
    for argumento in args:
        candidatos = {argumento, argumento.partition("=")[2], argumento.lstrip("@")}
        if re.match(r"-[A-Za-z][/.]", argumento):
            candidatos.add(argumento[2:])         # -C/caminho
        for candidato in candidatos - {""}:
            if candidato.startswith("-") or len(candidato) > 4096 or "://" in candidato:
                continue
            caminho = Path(os.path.realpath(pasta / candidato))
            if e_segredo(caminho):
                return "mexe com senhas ou chaves"
            if e_sensivel(caminho) and (os.path.exists(caminho) or "/" in candidato):
                return "mexe em configuração pessoal"
            if casa().is_relative_to(caminho):
                return "alcança a pasta pessoal inteira"
    return None


def motivo_sempre(args: list[str], pasta: Path) -> str | None:
    """Por que este comando confirma sempre, ou None se o risco é o comum."""
    nomes, resto = _nomes(args[0], pasta), args[1:]
    if any(marca in a for a in args for marca in _MARCAS_DE_CONTEINER):
        return "contêiner, que equivale a root"
    for nome in nomes:
        if nome in _MOTIVO:
            return _MOTIVO[nome]
        if nome.startswith(("mkfs", "fsck", "grub-", "docker", "podman", "ld-linux")):
            return "mexe em disco, inicialização ou contêiner"
        if _INTERPRETADOR.fullmatch(nome):
            # Só é comum rodar um arquivo que existe. O resto é código em linha ou vindo da entrada.
            if not resto or resto[0].startswith("-") or not os.path.isfile(pasta / resto[0]):
                return "roda código em linha"
    if "rm" in nomes and (_curtas(resto, "rR") or _longas(resto, "--r")
                          or sum(not a.startswith("-") for a in resto) > 1):
        return "apaga em massa"
    if "find" in nomes and _longas(resto, "-delete", "-exec", "-ok", "-fprint", "-fls"):
        return "apaga ou executa em massa"
    if nomes & {"fd", "fdfind"} and (_curtas(resto, "xX") or _longas(resto, "--exec")):
        return "executa em massa"
    if nomes & {"rg", "ripgrep"} and _longas(resto, "--pre", "--hostname-bin"):
        return "executa outro comando"
    if nomes & {"chmod", "chown", "chgrp"} and (_curtas(resto, "R") or _longas(resto, "--rec")):
        return "muda permissões em massa"
    if "rsync" in nomes and (_longas(resto, "--del", "--rem", "--rsh") or any(":" in a for a in resto)
                             or _curtas(resto, "e")):
        return "apaga em massa ou envia dados para fora"
    if nomes & {"tar", "bsdtar"} and (_longas(resto, "--to-c", "--checkpoint-a", "--use-c", "--rsh",
                                              "--remove", "--info-s", "--new-v") or _curtas(resto, "IF")):
        return "executa outro comando"
    if "git" in nomes:
        # `-c` e `--exec-path` antes do subcomando fazem o git rodar qualquer coisa.
        if _curtas(resto, "c") or _longas(resto, "--exec", "--config-env", "--upload", "--receive", "--ext"):
            return "executa outro comando"
        if set(resto) & _GIT_PERIGO:
            return "envia dados para fora ou apaga trabalho"
    if "systemctl" in nomes:
        verbos = [a for a in resto if not a.startswith("-")]
        if verbos and verbos[0] not in _SYSTEMCTL_LEITURA:
            return "mexe em inicialização, serviços ou energia"
    if nomes & {"npm", "pnpm", "yarn"} and set(resto) & {"publish", "exec", "dlx", "x", "login", "token"}:
        return "envia dados para fora ou executa programa de terceiros"
    if "kill" in nomes and any(re.fullmatch(r"-?1", a) for a in resto[1:]):
        return "encerra todos os programas"
    return _toca_sensivel(resto, pasta)


def _chama_root(args: list[str], pasta: Path) -> bool:
    if _nomes(args[0], pasta) & ROOT:
        return True
    # Atrás de env, timeout, xargs e parecidos.
    return any(_MOTIVO.get(n) == "executa outro comando" for n in _nomes(args[0], pasta)) and any(
        Path(a).name in ROOT for a in args[1:])


def preparar(args: dict[str, Any]) -> tuple[list[str], Path]:
    """Valida e devolve o que vai rodar. A confirmação e a execução passam por aqui, então o que
    aparece para a pessoa é o que roda."""
    lista = args.get("argumentos")
    if isinstance(lista, str):
        raise ErroDeFerramenta(
            'O argumento \'argumentos\' é uma lista, com cada parte separada: ["ls", "-l", "/tmp"]. Não há shell.')
    if not isinstance(lista, list) or not lista or not all(isinstance(a, str) for a in lista):
        raise ErroDeFerramenta("O argumento 'argumentos' precisa ser uma lista de textos, começando pelo programa.")
    if len(lista) > 200 or sum(map(len, lista)) > 100_000:
        raise ErroDeFerramenta("O comando é longo demais.")
    if any("\0" in a for a in lista) or not lista[0].strip():
        raise ErroDeFerramenta("O comando tem um argumento inválido.")
    pasta = resolver(texto(args, "pasta", padrao="~"))
    if not os.path.isdir(pasta):
        raise ErroDeFerramenta(f"A pasta {pasta} não existe.")
    # Sem shell, ninguém troca o ~ pela pasta pessoal.
    comando = [str(Path.home()) + a[1:] if a == "~" or a.startswith("~/") else a for a in lista]
    return comando, pasta


def _risco(args: dict[str, Any]) -> Risco:
    try:
        comando, pasta = preparar(args)
        if _chama_root(comando, pasta) or motivo_sempre(comando, pasta):
            return Risco.SEMPRE
    except (ErroDeFerramenta, OSError, ValueError):
        return Risco.SEMPRE
    return Risco.MUDA


def _recusar_root(comando: list[str], pasta: Path) -> None:
    if _chama_root(comando, pasta):
        raise ErroDeFerramenta(
            "Aqui não se usa sudo, su, pkexec nem doas. Para comando de administrador, use executar_root, "
            "com os argumentos sem o sudo.")


def _descrever(args: dict[str, Any]) -> tuple[str, str]:
    comando, pasta = preparar(args)
    _recusar_root(comando, pasta)     # nem chega a perguntar
    motivo = motivo_sempre(comando, pasta)
    resumo = f"Rodar {visivel(Path(comando[0]).name)[:60]}" + (f". Atenção: {motivo}" if motivo else "")
    return resumo, f"{visivel(shlex.join(comando))}\n\nNa pasta: {visivel(str(pasta))}"


def criar(config: dict[str, Any]) -> list[Ferramenta]:
    limite_s = float(config.get("limite_comando_s", 60))
    maximo = int(config.get("max_texto_comando", 5500))

    async def executar(args: dict[str, Any], ctx: Contexto) -> Resultado:
        comando, pasta = preparar(args)
        _recusar_root(comando, pasta)
        programa = shutil.which(comando[0]) if "/" not in comando[0] else str(pasta / comando[0])
        if not programa or not os.access(programa, os.X_OK) or os.path.isdir(programa):
            raise ErroDeFerramenta(
                f"O programa '{comando[0][:80]}' não existe. Não há shell: comandos como cd, alias, | e > não funcionam.")
        ctx.informar(f"Rodando {Path(comando[0]).name[:40]}", None)
        saida = await rodar(["setpriv", "--no-new-privs", "--", *comando], pasta=str(pasta),
                            limite_s=limite_s, limite_saida=maximo)
        partes = [saida.texto.strip() or "(sem saída)"]
        if saida.estourou:
            partes.append(f"[passou de {limite_s:.0f} segundos e foi encerrado]")
        elif saida.codigo:
            partes.append(f"[terminou com erro, código {saida.codigo}]")
        if saida.restos:
            partes.append("[deixou programas no fundo, que foram encerrados. Para abrir um programa, use abrir]")
        return Resultado("\n".join(partes), ok=not saida.estourou and saida.codigo == 0, externo=True)

    return [Ferramenta(
        nome="executar",
        descricao="Roda um comando no computador, sem root e sem shell. Use só quando nenhuma outra ferramenta servir.",
        parametros=objeto({
            "argumentos": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                           "description": 'Programa e argumentos separados: ["git", "status"]'},
            "pasta": {"type": "string", "description": "Onde rodar. Vazio: pasta pessoal"},
        }, ["argumentos"]),
        executar=executar, risco=_risco, descrever=_descrever, grupo="acoes",
        limite_s=limite_s + 10,
    )]
