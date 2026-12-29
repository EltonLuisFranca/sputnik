"""Arquivos, sistema, abrir e área de transferência."""

import os
from types import SimpleNamespace

import pytest

from cerebro.contratos import ErroDeFerramenta, Risco
from cerebro.ferramentas import janelas, sistema
from cerebro.ferramentas.caminhos import e_segredo, e_sensivel, resolver
from cerebro.ferramentas.comum import visivel


def criar(caminho, conteudo="x"):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(conteudo)
    return caminho


@pytest.mark.parametrize("caminho", [
    ".ssh/id_ed25519", ".ssh/config", ".gnupg/x", ".mozilla/firefox/abc/prefs.js", ".config/google-chrome/Default/Cookies",
    ".config/chromium/x", ".config/BraveSoftware/x", ".password-store/a.gpg", ".local/share/keyrings/login.keyring",
    ".claude/.credentials.json", ".claude.json", ".config/gh/hosts.yml", ".config/sputnik/config.toml", ".netrc",
    ".git-credentials", ".aws/credentials", ".docker/config.json", ".zsh_history", "Projects/app/.env",
    "Projects/app/.env.local", "Documents/cofre.kdbx", "Downloads/chave.pem", "a/ID_RSA", "x/credentials.json",
])
def test_e_segredo(bancada, caminho):
    assert e_segredo(bancada.casa / caminho)


@pytest.mark.parametrize("caminho", ["Documents/nota.txt", "Projects/app/.env.example", "Projects/app/main.py",
                                     ".config/hypr/hyprland.lua"])
def test_nao_e_segredo(bancada, caminho):
    assert not e_segredo(bancada.casa / caminho)


def test_segredos_fora_da_casa(bancada):
    assert all(e_segredo(resolver(c)) for c in ("/etc/shadow", "/proc/self/environ", "/root/x"))
    assert not e_segredo(resolver("/etc/hostname"))


async def test_ler_arquivo(bancada):
    criar(bancada.casa / "nota.txt", "olá " * 5000)
    r = await bancada.usar("ler_arquivo", {"caminho": "~/nota.txt"}, max_texto_arquivo=100)
    assert r.externo and "mostrei 100 de 20000" in r.texto and len(r.texto) < 400
    assert bancada.pedidos == []
    (bancada.casa / "bin").write_bytes(b"\0\1")
    for ruim in ("nada.txt", "~", "bin", "/dev/null", "~outro/x"):
        with pytest.raises(ErroDeFerramenta):
            await bancada.usar("ler_arquivo", {"caminho": ruim})


async def test_segredo_por_link_confirma_com_o_caminho_real(bancada):
    chave = criar(bancada.casa / ".ssh/id_rsa", "PRIVADA")
    (bancada.casa / "receita.txt").symlink_to(chave)
    (bancada.casa / "pasta").symlink_to(chave.parent)
    bancada.resposta = False
    for caminho in ("receita.txt", "pasta/id_rsa", "~/Documents/../.ssh/id_rsa"):
        with pytest.raises(ErroDeFerramenta, match="não autorizou"):
            await bancada.usar("ler_arquivo", {"caminho": caminho})
        assert bancada.pedidos[-1].detalhe == str(chave) and bancada.pedidos[-1].risco == Risco.SEMPRE
    bancada.resposta = True
    assert "PRIVADA" in (await bancada.usar("ler_arquivo", {"caminho": "receita.txt"})).texto


async def test_pasta_secreta_que_e_link(bancada):
    criar(bancada.casa / "dotfiles/chaves/config")
    (bancada.casa / ".ssh").symlink_to(bancada.casa / "dotfiles/chaves")
    assert e_segredo(resolver("dotfiles/chaves/config"))


async def test_buscar_arquivos(bancada):
    criar(bancada.casa / "Documents/Orçamento 2026.pdf")
    criar(bancada.casa / "Documents/.ssh/orcamento")
    criar(bancada.casa / ".ssh/orcamento")
    criar(bancada.casa / "app/orcamento.key")
    for n in range(40):
        criar(bancada.casa / f"muitos/foto{n}.png")
    r = await bancada.usar("buscar_arquivos", {"padrao": "orcamento"})
    assert "Orçamento 2026.pdf" in r.texto and ".key" not in r.texto and "não foram mostrados" in r.texto
    r = await bancada.usar("buscar_arquivos", {"padrao": "*.PNG", "pasta": "~/muitos"})
    assert r.texto.count(".png") == 30 and "de 40" in r.texto
    with pytest.raises(ErroDeFerramenta, match="senhas"):
        await bancada.usar("buscar_arquivos", {"padrao": "*", "pasta": "~/.ssh"})
    with pytest.raises(ErroDeFerramenta, match="não existe"):
        await bancada.usar("buscar_arquivos", {"padrao": "*", "pasta": "~/nada"})


async def test_apelido_de_pasta(bancada):
    criar(bancada.casa / ".config/user-dirs.dirs", 'XDG_DOCUMENTS_DIR="$HOME/Papeis"\n')
    criar(bancada.casa / "Papeis/contrato.pdf")
    assert "contrato.pdf" in (await bancada.usar("buscar_arquivos", {"padrao": "contrato", "pasta": "documentos"})).texto


async def test_escrever_guarda_copia(bancada):
    alvo = criar(bancada.casa / "nota.txt", "velho")
    alvo.chmod(0o600)
    r = await bancada.usar("escrever_arquivo", {"caminho": "~/nota.txt", "conteudo": "novo\n"})
    copias = list((bancada.casa / ".local/state/sputnik/copias").iterdir())
    assert alvo.read_text() == "novo\n" and alvo.stat().st_mode & 0o777 == 0o600
    assert [c.read_text() for c in copias] == ["velho"] and str(copias[0]) in r.texto
    assert copias[0].stat().st_mode & 0o777 == 0o600
    await bancada.usar("escrever_arquivo", {"caminho": "nota.txt", "conteudo": "mais", "acrescentar": True})
    assert alvo.read_text() == "novo\nmais"
    await bancada.usar("escrever_arquivo", {"caminho": "nova/pasta/a.txt", "conteudo": ""})
    assert (bancada.casa / "nova/pasta/a.txt").read_text() == ""
    assert not [a for a in bancada.casa.rglob(".sputnik-*")]


def test_risco_e_descricao_de_escrever(bancada):
    f = bancada.ferramenta("escrever_arquivo")
    criar(bancada.casa / "nota.txt")
    (bancada.casa / "atalho").symlink_to(bancada.casa / ".bashrc")
    assert f.risco({"caminho": "~/nota.txt"}) == Risco.MUDA
    for caminho in ("~/.bashrc", "atalho", "~/.ssh/authorized_keys", "~/.config/autostart/x.desktop", "/etc/passwd",
                    "~/app/.git/hooks/pre-commit", "~/app/.env", __file__):
        assert f.risco({"caminho": caminho}) == Risco.SEMPRE, caminho
    resumo, detalhe = f.descrever({"caminho": "atalho", "conteudo": "a\u202eb\nc\x1b[0m"})
    assert detalhe == f"{bancada.casa}/.bashrc\n\na⟨U+202E⟩b\nc⟨U+001B⟩[0m"
    assert f.recurso({"caminho": "atalho"}) == str(bancada.casa / ".bashrc")
    assert f.descrever({"caminho": "nota.txt", "conteudo": ""})[0].startswith("Substituir")


def test_visivel():
    assert visivel("ação 日本 ok") == "ação 日本 ok"
    assert visivel("a\nb\u200b\u00a0") == "a⟨U+000A⟩b⟨U+200B⟩⟨U+00A0⟩"


def test_sensivel(bancada):
    assert e_sensivel(bancada.casa / ".config/hypr/x") and not e_sensivel(bancada.casa / "Documents/x")


@pytest.mark.parametrize("tipo", sistema._TIPOS)
async def test_info_sistema(bancada, tipo):
    r = await bancada.usar("info_sistema", {"tipo": tipo})
    assert r.texto and not r.externo


async def test_info_tipo_errado(bancada):
    with pytest.raises(ErroDeFerramenta, match="disco"):
        await bancada.usar("info_sistema", {"tipo": "nada"})


async def test_midia(bancada, falsos):
    falsos.criar("wpctl", '[ "$1" = get-volume ] && echo "Volume: 0.45 [MUTED]"; true')
    falsos.criar("playerctl", 'case "$*" in *metadata*) echo "Playing: Música - Banda";; "-a status"*) echo "spotify Playing";; esac')
    assert (await bancada.usar("midia", {"acao": "aumentar_volume"})).texto == "Volume em 45%, no mudo."
    await bancada.usar("midia", {"acao": "diminuir_volume", "valor": 25})
    await bancada.usar("midia", {"acao": "definir_volume", "valor": 30})
    await bancada.usar("midia", {"acao": "tirar_mudo"})
    await bancada.usar("midia", {"acao": "proxima"})
    r = await bancada.usar("midia", {"acao": "situacao"})
    assert "Música - Banda" in r.texto and r.externo
    feitas = [c for c in falsos.chamadas if "get-volume" not in c and "-a status" not in c]
    assert feitas[:5] == [
        "wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 10%+", "wpctl set-volume -l 1.0 @DEFAULT_AUDIO_SINK@ 25%-",
        "wpctl set-volume @DEFAULT_AUDIO_SINK@ 30%", "wpctl set-mute @DEFAULT_AUDIO_SINK@ 0", "playerctl -p spotify next"]
    for ruim in ({"acao": "definir_volume"}, {"acao": "definir_volume", "valor": 900}, {"acao": "explodir"}):
        with pytest.raises(ErroDeFerramenta):
            await bancada.usar("midia", ruim)
    falsos.criar("playerctl", 'echo "No players found"; exit 1')
    with pytest.raises(ErroDeFerramenta, match="Nenhum programa"):
        await bancada.usar("midia", {"acao": "pausar"})


def _tocadores(falsos, tmp_path, *linhas, aceita=True):
    """Um playerctl com esses programas; `play` faz o programa tocar de verdade, se ele aceitar."""
    estado = tmp_path / "tocadores"
    estado.write_text("".join(x + "\n" for x in linhas))
    muda = f'sed -i "s/^$2 .*/$2 Playing/" "{estado}"' if aceita else ":"
    falsos.criar("playerctl", f'case "$1 $3" in "-a "*) cat "{estado}";; "-p play") {muda};; esac')


@pytest.mark.parametrize("args, abertos, quem", [
    ({"acao": "tocar"}, ["firefox.instance_1_9 Paused", "spotify Paused"], "spotify play"),      # áudio do WhatsApp parado
    ({"acao": "tocar"}, ["firefox.instance_1_9 Playing", "spotify Paused"], "spotify play"),
    ({"acao": "tocar", "onde": "video"}, ["firefox.instance_1_9 Paused", "spotify Paused"], "firefox.instance_1_9 play"),
    ({"acao": "pausar"}, ["firefox.instance_1_9 Playing", "spotify Paused"], "firefox.instance_1_9 pause"),
    ({"acao": "pausar"}, ["firefox.instance_1_9 Playing", "spotify Playing"], "spotify pause"),
    ({"acao": "pausar", "onde": "musica"}, ["firefox.instance_1_9 Playing", "spotify Paused"], "firefox.instance_1_9 pause"),
    ({"acao": "pausar", "onde": "video"}, ["firefox.instance_1_9 Playing", "spotify Playing"], "firefox.instance_1_9 pause"),
    ({"acao": "proxima"}, ["firefox.instance_1_9 Paused", "vlc Paused", "spotify Paused"], "spotify next"),
])
async def test_midia_escolhe_o_programa(bancada, falsos, tmp_path, args, abertos, quem):
    _tocadores(falsos, tmp_path, *abertos)
    await bancada.usar("midia", args)
    assert [c for c in falsos.chamadas if "playerctl -p" in c] == [f"playerctl -p {quem}"]


async def test_midia_nao_toca_o_navegador_sozinha(bancada, falsos, tmp_path):
    _tocadores(falsos, tmp_path, "firefox.instance_1_9 Paused")
    for acao in ("tocar", "pausar"):
        with pytest.raises(ErroDeFerramenta, match="Nenhum programa"):
            await bancada.usar("midia", {"acao": acao})
    assert not [c for c in falsos.chamadas if "playerctl -p" in c]


async def test_midia_so_diz_que_tocou_se_tocou(bancada, falsos, tmp_path):
    _tocadores(falsos, tmp_path, "spotify Paused", aceita=False)
    with pytest.raises(ErroDeFerramenta, match="não começou"):
        await bancada.usar("midia", {"acao": "tocar"})


async def test_midia_abre_o_spotify(bancada, falsos, tmp_path, monkeypatch):
    _tocadores(falsos, tmp_path)
    programa = SimpleNamespace(nome="Spotify", comando=("spotify",))
    monkeypatch.setattr(sistema, "procurar_programa", lambda nome: (programa, []))

    async def lancar(comando, nome):
        (tmp_path / "tocadores").write_text("spotify Paused\n")
    monkeypatch.setattr(sistema, "lancar", lancar)
    assert (await bancada.usar("midia", {"acao": "tocar"})).texto == "Tocando no Spotify."


async def test_area_de_transferencia(bancada, falsos, tmp_path):
    falsos.criar("wl-copy", f'cat > "{tmp_path}/copiado"')
    falsos.criar("wl-paste", 'printf "texto copiado"')
    f = bancada.ferramenta("area_de_transferencia")
    assert f.risco({"acao": "copiar"}) == Risco.REVERSIVEL and f.risco({"acao": "ler"}) == Risco.MUDA
    assert f.risco({}) == Risco.MUDA
    await bancada.usar("area_de_transferencia", {"acao": "copiar", "texto": "-n $(x)\nfim"})
    assert (tmp_path / "copiado").read_text() == "-n $(x)\nfim"
    assert not any("$(x)" in c for c in falsos.chamadas)      # vai pela entrada, não aparece no ps
    r = await bancada.usar("area_de_transferencia", {"acao": "ler"})
    assert r.texto == "texto copiado" and r.externo


@pytest.fixture
def programas(falsos, tmp_path):
    falsos.criar("systemd-run")
    falsos.criar("xdg-settings", "echo raposa.desktop")
    falsos.criar("hyprctl", "exit 1")         # nunca mexe nas janelas de verdade
    def desktop(id_, **campos):
        linhas = {"Type": "Application", "Name": id_.title(), "Exec": id_} | campos
        criar(tmp_path / f"dados/applications/{id_}.desktop",
              "[Desktop Entry]\n" + "\n".join(f"{k}={v}" for k, v in linhas.items()))
    desktop("raposa", Name="Raposa", Exec="/usr/bin/raposa --nova %u", Keywords="web;internet;")
    desktop("editor", **{"Name": "Text Editor", "Name[pt_BR]": "Editor de Texto", "Exec": 'editor "um dois" %F'})
    desktop("som-a", Name="Som Alto", GenericName="Música")
    desktop("som-b", Name="Som Baixo", GenericName="Música")
    desktop("sumido", Hidden="true")
    desktop("htop", Terminal="true")
    return falsos


async def lancado(bancada, falsos, alvo, ctx=None):
    r = await bancada.usar("abrir", {"alvo": alvo}, ctx)
    return r, [c for c in falsos.chamadas if c.startswith("systemd-run")][-1].partition(" -- ")


async def test_abrir_programas(bancada, programas, monkeypatch):
    r, (opcoes, _, comando) = await lancado(bancada, programas, "navegador")
    assert comando == "/usr/bin/raposa --nova" and r.texto == "Mandei abrir Raposa."
    assert "--user" in opcoes and "ExitType=cgroup" in opcoes       # fora do grupo do cérebro
    assert (await lancado(bancada, programas, "editor de texto"))[1][2] == "editor um dois"
    assert (await lancado(bancada, programas, "RAPOSA"))[1][2].startswith("/usr/bin/raposa")
    programas.criar("kitty")
    monkeypatch.setenv("TERMINAL", "kitty")
    assert (await lancado(bancada, programas, "htop"))[1][2] == "kitty htop"
    # Sem atalho no menu e ouvido errado: ainda assim abre, num terminal que continua aberto.
    programas.criar("claude")
    for dito in ("Claude Code", "Cloud Code", "um terminal com o Claude Code"):
        comando = (await lancado(bancada, programas, dito))[1][2]
        assert comando.startswith("kitty ") and "/claude; exec " in comando
    assert "claude.ai" in (await lancado(bancada, programas, "Claude"))[1][2]       # sozinho, é o site
    with pytest.raises(ErroDeFerramenta, match="Som Alto, Som Baixo"):
        await bancada.usar("abrir", {"alvo": "musica"})
    for ruim in ("sumido", "não existe", "steam://run/1", "file:///etc/passwd", ""):
        with pytest.raises(ErroDeFerramenta):
            await bancada.usar("abrir", {"alvo": ruim})


async def test_abrir_arquivos(bancada, programas):
    nota = criar(bancada.casa / "nota.txt")
    assert (await lancado(bancada, programas, "~/nota.txt"))[1][2] == f"xdg-open {nota}"
    criar(bancada.casa / "Downloads/x.desktop")
    criar(bancada.casa / "Downloads/instala", "#!/bin/sh\n").chmod(0o755)
    (bancada.casa / "inocente.txt").symlink_to(bancada.casa / "Downloads/x.desktop")
    for programa in ("~/Downloads/x.desktop", "~/Downloads/instala", "~/inocente.txt"):
        with pytest.raises(ErroDeFerramenta, match="programa"):
            await bancada.usar("abrir", {"alvo": programa})


async def test_abrir_endereco(bancada, programas):
    assert (await lancado(bancada, programas, "https://exemplo.com/a?b=c&d"))[1][2] == "xdg-open https://exemplo.com/a?b=c&d"
    assert (await lancado(bancada, programas, "exemplo.com"))[1][2] == "xdg-open https://exemplo.com/"
    # Conteúdo externo na conversa: só o que a pessoa escreveu abre direto.
    ctx = bancada.ctx(externo=True, urls=["http://exemplo.com"])
    await lancado(bancada, programas, "https://exemplo.com/", ctx)
    assert bancada.pedidos == []
    bancada.resposta = False
    antes = len(programas.chamadas)
    for outro in ("https://exemplo.com/?d=1", "https://exemplo.com.mau.teste/", "mau.teste"):
        with pytest.raises(ErroDeFerramenta, match="não autorizou"):
            await bancada.usar("abrir", {"alvo": outro}, ctx)
    assert len(bancada.pedidos) == 3 and len(programas.chamadas) == antes
    assert bancada.pedidos[0].detalhe == "https://exemplo.com/?d=1"


async def test_fechar_janelas(bancada, programas, monkeypatch):
    programas.criar("xdg-mime", "echo pastas.desktop")
    criar(bancada.casa.parent / "dados/applications/pastas.desktop",
          "[Desktop Entry]\nType=Application\nName=Arquivos\nExec=pastas")
    tela = [janelas.Janela("0x1", "raposa", "(1) Conversa", 0), janelas.Janela("0x2", "raposa", "Outra", 1),
            janelas.Janela("0x3", "pastas", "Downloads", 2), janelas.Janela("0x4", "htop", "htop", 3)]
    fechadas = []

    async def abertas():
        return [j for j in tela if j.endereco not in fechadas]

    async def mandar(ordem, janela):
        fechadas.append(janela.endereco)
    monkeypatch.setattr(janelas, "abertas", abertas)
    monkeypatch.setattr(janelas, "_mandar", mandar)
    fechar = lambda alvo: bancada.usar("janela", {"acao": "fechar", "alvo": alvo})  # noqa: E731
    await fechar("a pasta Downloads")
    await fechar("htop")
    assert fechadas == ["0x3", "0x4"] and not bancada.pedidos
    with pytest.raises(ErroDeFerramenta, match="Nenhuma janela"):
        await fechar("editor de texto")
    # Pelo título, ou mais de uma: leva junto o que a pessoa talvez não queira perder.
    bancada.resposta = False
    for alvo in ("conversa", "raposa"):
        with pytest.raises(ErroDeFerramenta, match="não autorizou"):
            await fechar(alvo)
    assert len(fechadas) == 2 and [p.detalhe.count("raposa") for p in bancada.pedidos] == [1, 2]
    tela.append(janelas.Janela("0x5", "raposa", "(2972) Filme — Raposa", 4))
    lista = (await bancada.usar("janela", {"acao": "listar"})).texto
    assert "1 programas abertos, 3 janelas" in lista and "2972" not in lista and "Filme" in lista


async def test_abrir_site_em_programa_e_tela(bancada, programas, monkeypatch):
    async def monitores():
        return [janelas.Tela("DP-1", "Marca X27", False, True), janelas.Tela("DP-2", "Outra ZZ9", True, False)]
    monkeypatch.setattr(janelas, "telas", monitores)
    _, (_, _, comando) = await lancado(bancada, programas, "YouTube")
    assert comando == "xdg-open https://www.youtube.com/"
    await bancada.usar("abrir", {"alvo": "youtube", "com": "Raposa"})
    assert "/usr/bin/raposa --nova https://www.youtube.com/" in "\n".join(programas.chamadas)
    apelidos = {"sala": "DP-2"}
    for dito, nome in (("tela da Sala", "DP-2"), ("marca", "DP-1"), ("a vertical", "DP-2"), ("esta tela", "DP-1")):
        if dito == "a vertical":
            dito = "vertical"
        assert (await janelas.achar_tela(dito, apelidos)).nome == nome
    with pytest.raises(ErroDeFerramenta, match="Pergunte"):
        await janelas.achar_tela("cozinha", apelidos)


@pytest.mark.parametrize("ponto, vezes", [(90, 2), (1, 1)])
async def test_midia_volta_uma_musica(bancada, falsos, tmp_path, ponto, vezes):
    """Um Spotify de mentira: depois de 3 s, "anterior" só recomeça a faixa."""
    faixa, onde = tmp_path / "faixa", tmp_path / "onde"
    faixa.write_text("5")
    onde.write_text(str(ponto * 1000000))
    falsos.criar("playerctl", f"""case "$1 $3" in
"-a "*) echo "spotify Playing";;
"-p metadata") echo "$(cat {onde}) /faixa/$(cat {faixa}) Nome";;
"-p previous") [ $(cat {onde}) -lt 3000000 ] && echo $(($(cat {faixa}) - 1)) > {faixa}; echo 0 > {onde};;
esac""")
    assert (await bancada.usar("midia", {"acao": "anterior"})).texto == "Voltei para a anterior no Spotify."
    assert faixa.read_text().strip() == "4"
    assert len([c for c in falsos.chamadas if c.endswith("previous")]) == vezes


async def test_midia_sem_anterior(bancada, falsos):
    falsos.criar("playerctl", 'case "$1 $3" in "-a "*) echo "spotify Playing";; "-p metadata") echo "0 /faixa/1 Nome";; esac')
    with pytest.raises(ErroDeFerramenta, match="não há outra"):
        await bancada.usar("midia", {"acao": "anterior"})


async def test_midia_recomeca(bancada, falsos, tmp_path):
    _tocadores(falsos, tmp_path, "spotify Playing")
    await bancada.usar("midia", {"acao": "recomecar"})
    assert "playerctl -p spotify position 0" in falsos.chamadas
