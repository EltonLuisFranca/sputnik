#!/bin/sh
# Pesquisa do Sputnik em contêiner. Pode ser repetido sem estragar nada.
# Uso: searxng.sh subir | parar | remover | situacao
# "remover" apaga só o contêiner e a rede deste projeto. O segredo e a imagem ficam.
set -eu

aqui=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
config="${XDG_CONFIG_HOME:-$HOME/.config}/sputnik"
segredo="${SPUTNIK_SEARXNG_ENV:-$config/searxng.env}"

gerar_segredo() {
    [ -s "$segredo" ] && return
    valor=$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')
    (umask 077
     mkdir -p "$(dirname -- "$segredo")"
     printf 'SPUTNIK_SEARXNG_SEGREDO=%s\n' "$valor" > "$segredo")
}

compor() {
    # Só "subir" cria o segredo. Os outros comandos funcionam sem ele.
    [ -s "$segredo" ] || { segredo=/dev/null; export SPUTNIK_SEARXNG_SEGREDO=nenhum; }
    docker compose --env-file "$segredo" -f "$aqui/compose.yml" "$@"
}

case "${1:-}" in
    subir)    gerar_segredo; compor up -d --wait --wait-timeout 90 ;;
    parar)    compor stop ;;
    remover)  compor down ;;
    situacao) compor ps ;;
    *) echo "Uso: $0 subir | parar | remover | situacao" >&2; exit 2 ;;
esac
