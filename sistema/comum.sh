# Partes comuns de instalar e desinstalar. Não é para rodar sozinho.
dados="${XDG_DATA_HOME:-$HOME/.local/share}/sputnik"
estado="${XDG_STATE_HOME:-$HOME/.local/state}/sputnik"
config="${XDG_CONFIG_HOME:-$HOME/.config}/sputnik"
unidades="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
hyprland="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/hyprland.lua"
comando="$HOME/.local/bin/sputnik"
programa="$dados/programa"
servicos=(sputnik-cerebro.service sputnik-card.service sputnik-ollama.service)
marca="-- Sputnik (atalhos)"

# Só para teste: outra raiz no lugar de /, sem pedir senha.
raiz="${SPUTNIK_RAIZ:-}"
simular=nao sim=nao sem_root=nao sem_iniciar=nao

diz()    { printf '%s\n' "$*"; }
titulo() { printf '\n== %s\n' "$*"; }
erro()   { printf 'Erro: %s\n' "$*" >&2; exit 1; }

# Mostra o comando e o executa, menos com --simular.
faz() {
    printf '  '; printf ' %q' "$@"; echo
    [ "$simular" = sim ] || "$@"
}

# pergunta "texto" s|n : a resposta padrão vale também com --sim e --simular
pergunta() {
    local r padrao="$2"
    if [ "$sim" = sim ] || [ "$simular" = sim ]; then diz "$1 [${padrao}]"; [ "$padrao" = s ]; return; fi
    read -r -p "$1 [$([ "$padrao" = s ] && echo S/n || echo s/N)] " r || { echo; return 1; }  # sem ninguém para responder, é não
    [[ "${r:-$padrao}" =~ ^[sSyY] ]]
}

# Roda um roteiro como root, mostrado inteiro antes. É a única parte que pede senha.
como_root() {
    local roteiro="$1" i
    for ((i = 2; i <= $#; i++)); do roteiro=${roteiro//"\$$((i - 1))"/"${!i}"}; done
    diz "   Como administrador:"
    sed 's/^/     /' <<<"$roteiro"
    [ "$simular" = sim ] && return
    if [ -n "$raiz" ]; then sh -euc "$1" sh "${@:2}"; else sudo -- /bin/sh -euc "$1" sh "${@:2}"; fi
}

# Nunca fala com o systemd da sessão quando a HOME não é a de verdade.
proteger_sessao() {
    [ "$(id -u)" != 0 ] || erro "rode com o seu usuário comum. A parte de administrador pede senha na hora."
    if [ "$HOME" != "$(getent passwd "$(id -u)" | cut -d: -f6)" ]; then
        sem_iniciar=sim
        [ -n "$raiz" ] || sem_root=sim
        diz "HOME diferente da sua: não vou mexer nos serviços da sessão."
    fi
}

servico() { [ "$sem_iniciar" = sim ] || faz systemctl --user "$@"; }
