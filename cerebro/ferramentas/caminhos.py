"""Resolve caminhos e decide quais guardam segredos ou mudam o que roda na máquina."""

from __future__ import annotations

import fnmatch
import os
import re
from functools import lru_cache
from pathlib import Path

from cerebro.contratos import ErroDeFerramenta

# Relativos à pasta pessoal. Vale para o próprio caminho e para tudo que está dentro dele.
_NAVEGADORES = ("google-chrome*", "chromium*", "BraveSoftware", "microsoft-edge*", "vivaldi*",
                "opera*", "zen", "thorium*", "net.imput.helium")
_PASTAS_SECRETAS = (
    ".ssh", ".gnupg", ".pki", ".password-store", ".aws", ".azure", ".kube", ".docker", ".age",
    ".mozilla", ".thunderbird", ".librewolf", ".zen", ".floorp", ".waterfox", ".tor-browser",
    ".var/app", "snap",
    ".local/share/keyrings", ".local/share/kwalletd", ".local/share/gnome-keyring",
    ".local/share/password-store", ".local/share/qutebrowser",
    ".claude", ".claude.json*", ".codex", ".gemini", ".netrc", ".git-credentials", ".npmrc",
    ".yarnrc*", ".pypirc", ".gem/credentials", ".m2/settings*.xml", ".cargo/credentials*",
    ".vault-token", ".terraform.d", ".pgpass", ".my.cnf", ".s3cfg", ".boto",
    ".composer/auth.json", ".bash_history", ".zsh_history", ".histfile", ".python_history",
    ".local/share/fish/fish_history", ".local/state/zsh", ".local/state/bash",
    *(f".config/{n}" for n in (
        *_NAVEGADORES, "mozilla", "qutebrowser", "sputnik", "gh", "hub", "glab-cli", "gcloud",
        "git/credentials", "rclone", "op", "1Password", "Bitwarden*", "keepassxc", "KeePass*",
        "sops", "composer/auth.json", "discord*", "Slack", "Signal*", "WhatsApp*", "Element",
        "Code*/User/globalStorage", "VSCodium/User/globalStorage", "github-copilot", "claude*",
        "Claude*", "containers/auth.json", "stripe", "doctl", "heroku", "wireguard")),
    *(f".cache/{n}" for n in (*_NAVEGADORES, "mozilla", "zen", "librewolf")),
)
_NOMES_SECRETOS = (
    ".env", ".env.*", "*.env", ".envrc", "*.kdbx", "*.kdb", "*.pem", "*.key", "*.p12", "*.pfx",
    "*.jks", "*.keystore", "*.ovpn", "*.gpg", "*.pgp", "*.age", "*.ppk", "id_rsa*", "id_dsa*",
    "id_ecdsa*", "id_ed25519*", "credentials", "credentials.*", "*credenciais*", "secrets",
    "secrets.*", "segredos", "segredos.*", "token", "token.*", "tokens", "tokens.*", "*senhas*",
    "*passwords*", ".htpasswd", "shadow*", "gshadow*", "cookies.sqlite*", "logins.json", "key4.db",
    "login data*", "client_secret*.json", "service-account*.json", "wg*.conf", "auth.json",
    "*seed phrase*",
)
_MODELOS_DE_ENV = (".env.example", ".env.sample", ".env.template", ".env.dist")
_FORA_DA_CASA = ("/root", "/etc/shadow*", "/etc/gshadow*", "/etc/sudoers*", "/etc/ssh",
                 "/etc/wireguard", "/etc/NetworkManager/system-connections", "/run/secrets",
                 "/var/lib/docker", "/run/user/*/keyring*", "/run/user/*/gnupg*")

_APELIDOS = {
    "documentos": "XDG_DOCUMENTS_DIR", "documents": "XDG_DOCUMENTS_DIR",
    "downloads": "XDG_DOWNLOAD_DIR", "transferências": "XDG_DOWNLOAD_DIR",
    "imagens": "XDG_PICTURES_DIR", "fotos": "XDG_PICTURES_DIR", "pictures": "XDG_PICTURES_DIR",
    "vídeos": "XDG_VIDEOS_DIR", "videos": "XDG_VIDEOS_DIR",
    "músicas": "XDG_MUSIC_DIR", "musicas": "XDG_MUSIC_DIR", "music": "XDG_MUSIC_DIR",
    "área de trabalho": "XDG_DESKTOP_DIR", "desktop": "XDG_DESKTOP_DIR",
}


def casa() -> Path:
    return Path(os.path.realpath(Path.home()))


def _apelido(nome: str) -> Path | None:
    chave = _APELIDOS.get(nome.casefold())
    if not chave:
        return None
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    try:
        conteudo = (base / "user-dirs.dirs").read_text()
    except OSError:
        return None
    if achado := re.search(rf'^{chave}="(.+)"', conteudo, re.M):
        return Path(achado[1].replace("$HOME", str(Path.home())))
    return None


def resolver(caminho: str) -> Path:
    """Caminho absoluto e sem links simbólicos. O que não é absoluto parte da pasta pessoal."""
    if caminho.startswith("~") and caminho != "~" and not caminho.startswith("~/"):
        raise ErroDeFerramenta("Use o caminho completo, começando com / ou ~/.")
    primeira, _, resto = caminho.partition("/")
    direto = Path.home() / Path(caminho).expanduser()
    if not os.path.exists(direto) and (apelido := _apelido(primeira)):
        direto = apelido / resto
    return Path(os.path.realpath(direto))


def _bate(caminho: str, padrao: str) -> bool:
    """Compara trecho por trecho, para `*` não atravessar uma barra."""
    partes, molde = caminho.split("/"), padrao.split("/")
    return len(partes) >= len(molde) and all(
        fnmatch.fnmatchcase(p.casefold(), m.casefold()) for p, m in zip(partes, molde)
    )


@lru_cache(maxsize=4)
def _secretas_por_link(pasta: Path) -> tuple[Path, ...]:
    """Destino das pastas secretas que são links, como um ~/.ssh que aponta para outro lugar."""
    achadas = []
    for padrao in _PASTAS_SECRETAS:
        for caminho in pasta.glob(padrao):
            real = Path(os.path.realpath(caminho))
            if real != caminho:
                achadas.append(real)
    return tuple(achadas)


def e_segredo(caminho: Path) -> bool:
    """`caminho` já resolvido. Vale também para o que está dentro de uma pasta secreta."""
    if any(
        nome.casefold() not in _MODELOS_DE_ENV
        and any(fnmatch.fnmatchcase(nome.casefold(), padrao) for padrao in _NOMES_SECRETOS)
        for nome in caminho.parts
    ):
        return True
    if caminho.is_relative_to("/proc"):
        # /proc/<pid>/environ e parecidos mostram segredos de outros programas.
        return len(caminho.parts) > 2 and (caminho.parts[2].isdigit() or "self" in caminho.parts[2])
    if any(_bate(str(caminho), padrao) for padrao in _FORA_DA_CASA):
        return True
    pasta = casa()
    if any(caminho.is_relative_to(real) for real in _secretas_por_link(pasta)):
        return True
    if not caminho.is_relative_to(pasta):
        return False
    relativo = str(caminho.relative_to(pasta))
    return any(_bate(relativo, padrao) for padrao in _PASTAS_SECRETAS)


def e_sensivel(caminho: Path) -> bool:
    """Segredos e configuração pessoal. Arquivos ocultos da casa definem o que roda ao entrar, os
    atalhos, os serviços e o próprio Sputnik: mudá-los é mexer em inicialização."""
    if e_segredo(caminho):
        return True
    codigo = Path(__file__).resolve().parents[2]
    if caminho.is_relative_to(codigo) or ".git" in caminho.parts:
        return True
    pasta = casa()
    return caminho.is_relative_to(pasta) and any(
        parte.startswith(".") for parte in caminho.relative_to(pasta).parts
    )
