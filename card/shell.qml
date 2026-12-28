// Sputnik: card flutuante. Só desenha e captura cliques; quem decide é o cérebro.
// Rodar em teste: SPUTNIK_TESTE=1 qs -p card
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

ShellRoot {
    id: raiz

    readonly property bool teste: Quickshell.env("SPUTNIK_TESTE") === "1"
    readonly property string pastaEstado: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/sputnik"
    readonly property string pastaConfig: (Quickshell.env("XDG_CONFIG_HOME") || Quickshell.env("HOME") + "/.config") + "/sputnik"

    // ── configuração do usuário ──
    FileView {
        path: raiz.pastaConfig + "/card.json"
        printErrors: false
        blockLoading: true
        watchChanges: true
        onFileChanged: reload()
        JsonAdapter {
            id: config
            property string corDestaque: "#4cc2ff"
            property bool reduzirMovimento: false
        }
    }

    // ── posição do card, por monitor ──
    FileView {
        id: arquivoPosicao
        path: raiz.pastaEstado + "/card.json"
        printErrors: false
        blockLoading: true
        JsonAdapter {
            id: posicao
            property string monitor: ""
            property var porMonitor: ({})
        }
    }

    function salvarPosicao(nome, cx, cy, embaixo) {
        const p = Object.assign({}, posicao.porMonitor);
        p[nome] = { cx: Math.round(cx), cy: Math.round(cy), embaixo: embaixo };
        posicao.porMonitor = p;
        posicao.monitor = nome;
        arquivoPosicao.writeAdapter();
    }

    // O monitor preferido fica guardado mesmo quando some: ao voltar, o card volta para ele.
    readonly property var tela: {
        const lista = Quickshell.screens;
        for (const t of lista)
            if (t.name === posicao.monitor)
                return t;
        return lista.length ? lista[0] : null;
    }

    function telaEm(gx, gy) {
        for (const t of Quickshell.screens)
            if (gx >= t.x && gx < t.x + t.width && gy >= t.y && gy < t.y + t.height)
                return t;
        return null;
    }

    function proximoMonitor() {
        const lista = Quickshell.screens;
        if (lista.length < 2)
            return;
        let i = 0;
        for (let k = 0; k < lista.length; k++)
            if (lista[k] === raiz.tela)
                i = k;
        posicao.monitor = lista[(i + 1) % lista.length].name;
        arquivoPosicao.writeAdapter();
    }

    // ── movimento reduzido: respeita a preferência do sistema ──
    property bool sistemaSemAnimacao: false
    readonly property bool reduzir: config.reduzirMovimento || sistemaSemAnimacao
    Process {
        running: true
        command: ["gsettings", "get", "org.gnome.desktop.interface", "enable-animations"]
        stdout: StdioCollector { onStreamFinished: raiz.sistemaSemAnimacao = text.trim() === "false" }
    }

    Modelo { id: dados }

    LazyLoader {
        active: raiz.teste
        component: Simulador { modelo: dados }
    }

    IpcHandler {
        target: "sputnik"
        function receber(json: string): void { dados.receberTexto(json); }
        function texto(): void { card.abrirCampo(); }
        function alternar(): void { card.aberto = !card.aberto; }
        function mudo(): void { dados.alternarMudo(); }
        function monitor(): void { raiz.proximoMonitor(); }
        function situacao(): string {
            return JSON.stringify({ vista: card.vista, estado: dados.estado, mudo: dados.mudo,
                monitor: raiz.tela ? raiz.tela.name : "", x: Math.round(card.x), y: Math.round(card.y),
                l: Math.round(card.width), a: Math.round(card.height), teclado: janela.modoTeclado });
        }
    }

    PanelWindow {
        id: janela

        // 0 nenhum, 1 sob demanda, 2 exclusivo (só um instante, para o atalho abrir o campo já digitando)
        readonly property int modoTeclado: card.pedindoTeclado ? 2 : (card.querTeclado ? 1 : 0)

        screen: raiz.tela
        visible: raiz.tela !== null
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        anchors { top: true; bottom: true; left: true; right: true }
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "sputnik"
        WlrLayershell.keyboardFocus: modoTeclado === 2 ? WlrKeyboardFocus.Exclusive
            : modoTeclado === 1 ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.None

        // Só o card recebe o mouse; o resto da superfície deixa o clique passar.
        mask: Region { item: card; radius: Math.round(card.radius) }

        Card {
            id: card
            modelo: dados
            destaque: config.corDestaque
            reduzir: raiz.reduzir
            areaL: janela.width
            areaA: janela.height
            nomeMonitor: raiz.tela ? raiz.tela.name : ""
            guardada: posicao.porMonitor[nomeMonitor] || null
            variosMonitores: Quickshell.screens.length > 1
            onSolto: (cx, cy, embaixo) => raiz.salvarPosicao(nomeMonitor, cx, cy, embaixo)
            onOutroMonitor: raiz.proximoMonitor()
            onSoltoFora: (x, y) => {
                const t = raiz.telaEm(raiz.tela.x + x, raiz.tela.y + y);
                if (t && t !== raiz.tela)
                    raiz.salvarPosicao(t.name, raiz.tela.x + x - t.x, raiz.tela.y + y - t.y,
                        raiz.tela.y + y - t.y > t.height / 2);
                else
                    card.assentar();
            }
        }
    }
}
