// Sputnik: card flutuante. Só desenha e captura cliques; quem decide é o cérebro.
// Rodar em teste: SPUTNIK_TESTE=1 qs -p card
import QtQuick
import QtQuick.Shapes
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Hyprland

ShellRoot {
    id: raiz
    // Sem recarga ao vivo: o instalador troca a pasta com o card aberto, e recarregar no meio disso derrubava
    // o Quickshell. Quem põe a versão nova no ar é o reinício do serviço.
    settings.watchFiles: false

    readonly property bool teste: Quickshell.env("SPUTNIK_TESTE") === "1"
    readonly property string pastaEstado: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/sputnik"
    readonly property string pastaConfig: (Quickshell.env("XDG_CONFIG_HOME") || Quickshell.env("HOME") + "/.config") + "/sputnik"

    // ── configuração do usuário ──
    FileView {
        id: arquivoConfig
        path: raiz.pastaConfig + "/card.json"
        printErrors: false
        blockLoading: true
        watchChanges: true
        onFileChanged: reload()
        JsonAdapter {
            id: config
            property string corDestaque: "#4cc2ff"
            property bool reduzirMovimento: false
            property string fundo: "grade"      // "grade": quadradinhos; "malha": mar de hexágonos
            property int barra: 0               // altura da barra onde o Sputnik está (sistema/barra-waybar). 0: flutua
            property int filete: 0              // raio dos cantos de fora, onde a barra encosta no topo
            property string corBarra: "black"
            property string corIlha: "#d97757"  // o degradê do Sputnik quando a barra cresce
            property string corCalendario: "#3f7cf4"
            property string corNotificacoes: "#8b5cf6"
            property string comandoMusica: "spotify"
            property var paginas: []            // extras: [{ nome, arquivo, icone, cor, modulo, partes }]
        }
    }

    readonly property var extras: (config.paginas || []).filter(p => p && p.nome && p.arquivo)
        .map(p => Object.assign({}, p, { arquivo: String(p.arquivo).replace(/^~(?=\/)/, Quickshell.env("HOME")) }))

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
            property int larguraBarra: 0
            property int notificacoesLimpas: 0
            property var notificacoesFora: []
            property string notificacoesSessao: ""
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

    // A área de trabalho à vista no monitor do card.
    readonly property var espaco: {
        const m = tela ? Hyprland.monitorFor(tela) : null;
        return m ? m.activeWorkspace : null;
    }

    function telaEm(gx, gy) {
        for (const t of Quickshell.screens)
            if (gx >= t.x && gx < t.x + t.width && gy >= t.y && gy < t.y + t.height)
                return t;
        return null;
    }

    function telaChamada(nome) {
        for (const t of Quickshell.screens)
            if (t.name === nome)
                return t;
        return raiz.tela;
    }

    // Leva o card para o monitor em uso. Diz se ele mudou.
    function irParaOMouse() {
        const nome = Hyprland.focusedMonitor ? Hyprland.focusedMonitor.name : "";
        if (!raiz.tela || nome === raiz.tela.name || !Quickshell.screens.some(t => t.name === nome))
            return false;
        posicao.monitor = nome;
        arquivoPosicao.writeAdapter();
        return true;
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
    Mouse { id: mouse; ativo: (card.vista === "repouso" && dados.ligado && !card.naBarra) || (card.ilha && card.aberto)
        || (card.ilha && ["painel", "confirmar"].indexOf(card.vista) >= 0) || dados.telaCheia }

    // ── cérebro ──
    // Se um dos dois cair, o card tenta de novo sozinho e pede tudo do zero ao voltar.
    Socket {
        id: cerebro
        path: Quickshell.env("XDG_RUNTIME_DIR") + "/sputnik/cerebro.sock"
        connected: !raiz.teste
        parser: SplitParser { onRead: linha => dados.receberTexto(linha) }
        onConnectionStateChanged: {
            dados.ligado = connected;
            if (connected) {
                write(JSON.stringify({ t: "sincronizar" }) + "\n");
                flush();
            } else {
                dados.receber({ t: "ola" });
                dados.falando = false;
                dados.estado = "repouso";
            }
        }
    }
    Timer {
        interval: 2000
        repeat: true
        running: !raiz.teste && !cerebro.connected
        triggeredOnStart: true
        onTriggered: { dados.ligado = false; cerebro.connected = true; }
    }
    Connections {
        target: dados
        enabled: !raiz.teste
        function onEnviar(msg) {
            if (!cerebro.connected)
                return;
            cerebro.write(JSON.stringify(msg) + "\n");
            cerebro.flush();
        }
    }

    // ── ligar e desligar ──
    // O card continua de pé: é ele que abre as outras páginas da barra, e é nele que se liga de novo.
    Process {
        id: energia
        property bool ligar: false
        command: [Quickshell.shellPath("../sistema/sputnik"), ligar ? "ligar" : "desligar"]
        onExited: codigo => {
            if (codigo !== 0)
                dados.trocando = "falhou";
            else if (!ligar)
                dados.trocando = "";
        }
    }
    Timer {     // o serviço subiu, mas o cérebro não respondeu
        interval: 30000
        running: dados.trocando === "ligando"
        onTriggered: dados.trocando = "falhou"
    }
    Connections {
        target: dados
        function onLigadoChanged() {
            if (dados.ligado && dados.trocando !== "desligando")
                dados.trocando = "";
        }
        function onEnergia(ligar) {
            if (raiz.teste)
                return;
            energia.ligar = ligar;
            energia.running = true;
        }
    }

    LazyLoader {
        active: raiz.teste
        component: Simulador { modelo: dados; onOlhar: (x, y) => { mouse.congelado = true; mouse.x = x; mouse.y = y; } }
    }

    IpcHandler {
        target: "sputnik"
        function receber(json: string): void { dados.receberTexto(json); }
        function texto(): void { card.abrirPagina("sputnik"); }
        // A largura da parte da barra que a ilha cobre (sistema/barra-mouse).
        function medida(largura: int): void {
            if (largura > 0 && largura !== posicao.larguraBarra) {
                posicao.larguraBarra = largura;
                arquivoPosicao.writeAdapter();
            }
        }
        // Clicou num módulo da barra: abre a página dele no monitor do clique, ou fecha se ela já estava lá.
        function barra(modulo: string): void {
            const extra = raiz.extras.find(e => e.modulo === modulo || (e.partes || {})[modulo]);
            const parte = extra && (extra.partes || {})[modulo] || "";
            const pagina = extra ? extra.nome : { "custom-media": "musica", "custom-macdate": "calendario", clock: "calendario",
                "custom-notifications": "notificacoes" }[modulo] || "sputnik";
            const mudou = raiz.irParaOMouse();
            mouse.acordar();
            const naParte = !card.paginaExtra || (card.paginaExtra.parte || "") === parte;
            if (!mudou && naParte && card.vista === (pagina === "sputnik" ? "painel" : pagina))
                card.fechar();
            else
                card.abrirPagina(pagina, parte);
        }
        function alternar(): void { card.aberto = !card.aberto; }
        function mudo(): void { dados.alternarMudo(); }
        function energia(): void { dados.alternarEnergia(); }
        function monitor(): void { raiz.proximoMonitor(); }
        function fundo(nome: string): void {
            if (["grade", "malha"].indexOf(nome) < 0)
                return;
            config.fundo = nome;
            arquivoConfig.writeAdapter();
        }
        function telacheia(ligado: bool, tela: string): void { dados.enviar({ t: "tela_cheia", ligado: ligado, tela: tela }); }
        function situacao(): string {
            return JSON.stringify({ vista: card.vista, naBarra: card.naBarra, estado: dados.estado, mudo: dados.mudo, ligado: dados.ligado,
                monitor: raiz.tela ? raiz.tela.name : "", telaCheia: grande.situacao, notificacoes: card.notificacoes.quantas, x: Math.round(card.x), y: Math.round(card.y),
                l: Math.round(card.width), a: Math.round(card.height), teclado: card.comTeclado });
        }
    }

    TelaCheia {
        id: grande
        modelo: dados
        tela: raiz.telaChamada(dados.telaCheiaEm)
        reduzir: raiz.reduzir
        ponteiro: Qt.point(mouse.x, mouse.y)
    }

    PanelWindow {
        id: janela

        screen: raiz.tela
        // Em tela cheia o card some. Só volta para pedir uma autorização, que nunca vale por voz.
        visible: raiz.tela !== null && (!grande.aberta || dados.confirmacao !== null)
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        anchors { top: true; bottom: true; left: true; right: true }
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "sputnik"
        WlrLayershell.keyboardFocus: card.comTeclado ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.None

        // Entrega o teclado ao card na hora e avisa quando a pessoa clica fora.
        HyprlandFocusGrab {
            windows: [janela]
            active: card.comTeclado
            onCleared: {
                card.comTeclado = false;
                if (card.ilha)
                    card.aberto = false;
            }
        }

        // Os cantos de fora, côncavos, onde a ilha encosta no topo da tela: continuam os da barra.
        component Canto: Shape {
            property bool direito: false
            y: 0
            width: config.filete; height: config.filete
            visible: card.visible && card.ilha && config.filete > 0
            opacity: card.opacity
            preferredRendererType: Shape.CurveRenderer
            transform: Scale { origin.x: config.filete / 2; xScale: direito ? -1 : 1 }
            ShapePath {
                strokeWidth: -1
                fillColor: card.color
                PathSvg { path: `M0 0 H${config.filete} V${config.filete} A${config.filete} ${config.filete} 0 0 0 0 0 Z` }
            }
        }
        Canto { x: card.x - width }
        Canto { x: card.x + card.width; direito: true }

        // Só o card recebe o mouse; o resto da superfície deixa o clique passar.
        mask: Region { item: card.naBarra ? null : card; radius: Math.round(card.radius) }

        Card {
            id: card
            modelo: dados
            destaque: config.corDestaque
            reduzir: raiz.reduzir
            fundo: config.fundo
            barra: config.barra
            larguraBarra: Math.max(0, posicao.larguraBarra - 2 * config.filete)
            corBarra: config.corBarra
            corIlha: config.corIlha
            corCalendario: config.corCalendario
            corNotificacoes: config.corNotificacoes
            notificacoes.limpas: posicao.notificacoesLimpas
            notificacoes.fora: posicao.notificacoesFora
            notificacoes.sessao: posicao.notificacoesSessao
            notificacoes.onGuardar: (limpas, fora, sessao) => {
                posicao.notificacoesLimpas = limpas;
                posicao.notificacoesFora = fora;
                posicao.notificacoesSessao = sessao;
                arquivoPosicao.writeAdapter();
            }
            comandoMusica: config.comandoMusica
            extras: raiz.extras
            telaOcupada: !!raiz.espaco && raiz.espaco.hasFullscreen
            areaL: janela.width
            areaA: janela.height
            nomeMonitor: raiz.tela ? raiz.tela.name : ""
            guardada: posicao.porMonitor[nomeMonitor] || null
            variosMonitores: Quickshell.screens.length > 1
            ponteiro: raiz.tela ? Qt.point(mouse.x - raiz.tela.x, mouse.y - raiz.tela.y) : Qt.point(0, 0)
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
