// As notificações na ilha: as ativas e o histórico do mako, por makoctl.
import QtQuick
import QtQuick.Shapes
import Quickshell
import Quickshell.Io
import "Entrada.js" as Entrada

Item {
    id: s
    property bool ligado: false     // acompanhar o mako
    property bool ativa: false
    property real entrada: 1
    property color cor: "#8b5cf6"
    // O que a pessoa já tirou da lista. O mako não deixa apagar o histórico, então quem chama guarda isto.
    property int limpas: 0          // tudo até este número
    property var fora: []           // e estas, uma a uma
    property string sessao: ""      // de qual execução do mako: ele recomeça a numerar quando reinicia
    signal guardar(int limpas, var fora, string sessao)

    property bool tem: false        // o mako respondeu
    property bool calado: false     // não perturbe
    property var todas: []
    property var vistas: ({})       // número → quando apareceu. O mako não conta; as de antes do card ficam sem hora
    property bool leu: false
    property int tentativas: 0
    readonly property var lista: todas.filter(n => n.id > limpas && fora.indexOf(n.id) < 0)
    readonly property int quantas: lista.length
    readonly property real alturaIdeal: Math.max(176, Math.min(340, quantas ? rolagem.contentHeight + 20 : 0))

    property real agora: Date.now()
    Timer { interval: 20000; repeat: true; triggeredOnStart: true; running: s.ativa; onTriggered: s.agora = Date.now() }
    function haQuanto(quando) {
        const m = Math.floor((agora - quando) / 60000);
        return !quando ? "" : m < 1 ? "agora" : m < 60 ? m + " min" : m < 1440 ? Math.floor(m / 60) + " h" : Math.floor(m / 1440) + " d";
    }
    // O corpo pode trazer marcação, e uma imagem nela seria baixada da internet: fica só o texto.
    function limpo(t) {
        return String(t || "").replace(/<[^>]*>/g, "").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"')
            .replace(/&(#39|apos);/g, "'").replace(/&amp;/g, "&").trim();
    }
    function desenhoDe(n) {
        for (const nome of [n.app_icon, n.desktop_entry, String(n.app_name || "").toLowerCase()]) {
            const f = String(nome || "").replace(/^file:\/\//, "");
            const achado = f.startsWith("/") ? "file://" + f : f && f.indexOf(":") < 0 ? Quickshell.iconPath(f, true) : "";
            if (achado)
                return achado;
        }
        return "";
    }

    function entender(texto) {
        const p = texto.split("\n@@@\n");
        let ativas, historico;
        try {
            ativas = JSON.parse(p[1]);
            historico = JSON.parse(p[2]);
        } catch (e) {       // o mako está fora ou reiniciando
            if (tentativas++ < 5)
                denovo.start();
            else
                tem = false;
            return;
        }
        tentativas = 0;
        if (p[0] !== sessao) {
            guardar(0, [], p[0]);
            vistas = {};
        }
        const novas = {}, juntas = {};
        for (const n of ativas.concat(historico)) {
            if (juntas[n.id])
                continue;
            novas[n.id] = n.id in vistas ? vistas[n.id] : leu ? Date.now() : 0;
            const titulo = limpo(n.summary), app = limpo(n.app_name);
            juntas[n.id] = { id: n.id, titulo: titulo || app, app: titulo ? app : "", corpo: limpo(n.body), desenho: desenhoDe(n),
                urgente: n.urgency === "critical" || n.urgency === "high" || n.urgency === 2, quando: novas[n.id] };
        }
        vistas = novas;
        todas = Object.values(juntas).sort((a, b) => b.id - a.id);
        calado = p[3].split("\n").indexOf("do-not-disturb") >= 0;
        tem = leu = true;
    }
    function tirar(id) {
        guardar(limpas, fora.filter(x => x > limpas).concat([id]), sessao);
        Quickshell.execDetached(["makoctl", "dismiss", "-n", String(id)]);
    }
    function limpar() {
        guardar(todas.reduce((m, n) => Math.max(m, n.id), limpas), [], sessao);
        Quickshell.execDetached(["makoctl", "dismiss", "-a"]);
    }
    function calar() {
        calado = !calado;
        Quickshell.execDetached(["makoctl", "mode", calado ? "-a" : "-r", "do-not-disturb"]);
    }

    Process {
        id: leitura
        property bool deNovo: false
        command: ["sh", "-c", "echo $(cat /proc/sys/kernel/random/boot_id; pgrep -u $(id -u) -x mako); echo @@@; makoctl list -j && echo @@@ && makoctl history -j && echo @@@ && makoctl mode"]
        stdout: StdioCollector { onStreamFinished: s.entender(text) }
        onExited: if (deNovo) { deNovo = false; running = true; }
    }
    // O mako avisa que algo mudou, sem dizer o quê. Assim nada fica perguntando à toa.
    Process {
        id: vigia
        running: s.ligado
        command: ["sh", "-c", "command -v makoctl >/dev/null || exit 3; exec gdbus monitor --session --dest org.freedesktop.Notifications --object-path /fr/emersion/Mako"]
        stdout: SplitParser { onRead: { s.tentativas = 0; junta.restart(); } }
        onExited: codigo => { if (codigo !== 3 && s.ligado) religar.start(); }
    }
    Timer { id: religar; interval: 5000; onTriggered: vigia.running = s.ligado }
    Timer { id: denovo; interval: 1500; onTriggered: junta.restart() }
    Timer {
        id: junta
        interval: 80
        onTriggered: if (leitura.running) leitura.deNovo = true; else leitura.running = true
    }

    component Letra: Text {
        color: "white"
        textFormat: Text.PlainText
        font { family: "Inter"; pixelSize: 13 }
    }
    component Sino: Shape {
        width: 16; height: 16
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: -1; fillColor: "white"
            PathSvg { path: "M8 0.5 C8.7 0.5 9.2 1 9.2 1.7 C11.6 2.3 13 4.2 13 6.8 V10 L14.5 12 V12.6 H1.5 V12 L3 10 V6.8 C3 4.2 4.4 2.3 6.8 1.7 C6.8 1 7.3 0.5 8 0.5 Z M6.2 13.6 H9.8 A1.8 1.8 0 0 1 6.2 13.6 Z" }
        }
    }

    // ── quantas, e os botões ──
    Column {
        anchors { left: parent.left; leftMargin: 32; top: parent.top; topMargin: 14 }
        Letra { text: "Notificações"; font { pixelSize: 16; weight: Font.DemiBold } }
        Item {
            width: 160; height: 86
            Letra {
                visible: s.quantas > 0
                anchors.verticalCenter: parent.verticalCenter
                text: s.quantas
                transformOrigin: Item.Left
                scale: 0.6 + 0.4 * Entrada.pula(s.entrada, 0.05)
                font { pixelSize: 76; weight: Font.Bold; letterSpacing: -3 }
            }
            Sino { visible: s.quantas === 0; x: 20; anchors.verticalCenter: parent.verticalCenter; scale: 3.2; transformOrigin: Item.Center; rotation: 25 * Math.sin(s.entrada * 14) * (1 - s.entrada) }
        }
        Botao {
            implicitHeight: 28
            texto: s.calado ? "Silenciadas" : "Não perturbe"
            enabled: s.tem
            fundo: s.calado ? "white" : Qt.rgba(1, 1, 1, 0.18)
            corTexto: s.calado ? Qt.darker(s.cor, 1.8) : "white"
            onClicado: s.calar()
        }
    }

    // ── a lista ──
    Column {
        anchors { left: rolagem.left; right: rolagem.right; verticalCenter: parent.verticalCenter }
        visible: s.quantas === 0
        spacing: 4
        Letra { anchors.horizontalCenter: parent.horizontalCenter; text: s.tem ? "Tudo em dia" : "O mako não respondeu"; font { pixelSize: 18; weight: Font.Bold } }
        Letra {
            anchors.horizontalCenter: parent.horizontalCenter
            text: !s.tem ? "É ele que recebe as notificações" : s.calado ? "Os avisos não aparecem na tela" : "Nenhuma notificação"
            color: Qt.rgba(1, 1, 1, 0.6)
        }
    }
    ListView {
        id: rolagem
        anchors { left: parent.left; leftMargin: 220; right: parent.right; rightMargin: 20; top: parent.top; topMargin: 10; bottom: parent.bottom; bottomMargin: 10 }
        visible: s.quantas > 0
        clip: true
        spacing: 6
        cacheBuffer: 4000       // são no máximo 50: com todas prontas, a altura é exata
        boundsBehavior: Flickable.StopAtBounds
        model: ScriptModel { values: s.lista; objectProp: "id" }
        footer: Item {
            width: rolagem.width; height: 40
            Botao { anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom } implicitHeight: 28; texto: "Limpar tudo"; onClicado: s.limpar() }
        }
        add: Transition { NumberAnimation { property: "opacity"; from: 0; to: 1; duration: 180 } }
        displaced: Transition { NumberAnimation { property: "y"; duration: 180; easing.type: Easing.OutCubic } }
        delegate: Rectangle {
            id: cartao
            required property var modelData
            required property int index
            readonly property real veio: Entrada.passo(s.entrada, 0.1 + Math.min(index, 5) * 0.08)
            transform: Translate { x: 60 * (1 - cartao.veio) }
            width: rolagem.width - 8
            height: Math.max(34, textos.height) + 20
            radius: 14
            color: Qt.rgba(1, 1, 1, passando.hovered ? 0.18 : 0.1)
            border { width: modelData.urgente ? 1 : 0; color: "#ff6961" }
            HoverHandler { id: passando }
            Rectangle {
                id: bola
                x: 10; y: 10
                width: 34; height: 34; radius: 17
                color: figura.status === Image.Ready ? "transparent" : Qt.rgba(1, 1, 1, 0.16)
                Image { id: figura; anchors.fill: parent; source: cartao.modelData.desenho; sourceSize: Qt.size(68, 68); fillMode: Image.PreserveAspectFit; asynchronous: true }
                Sino { anchors.centerIn: parent; visible: figura.status !== Image.Ready }
            }
            Column {
                id: textos
                anchors { left: bola.right; leftMargin: 10; right: parent.right; rightMargin: 10 }
                y: Math.max(10, (parent.height - height) / 2)
                spacing: 1
                Letra { width: parent.width - 48; text: cartao.modelData.titulo; elide: Text.ElideRight; maximumLineCount: 1; font.weight: Font.DemiBold }
                Letra { visible: text !== ""; width: parent.width; text: cartao.modelData.app; elide: Text.ElideRight; color: Qt.rgba(1, 1, 1, 0.55); font.pixelSize: 11 }
                Letra {
                    visible: text !== ""
                    width: parent.width
                    text: cartao.modelData.corpo
                    wrapMode: Text.Wrap; maximumLineCount: 3; elide: Text.ElideRight
                    color: Qt.rgba(1, 1, 1, 0.82)
                    font.pixelSize: 12
                }
            }
            Letra {
                anchors { right: parent.right; rightMargin: 12; top: parent.top; topMargin: 11 }
                visible: !passando.hovered
                text: s.haQuanto(cartao.modelData.quando)
                color: Qt.rgba(1, 1, 1, 0.5)
                font.pixelSize: 10
            }
            Rectangle {
                anchors { right: parent.right; rightMargin: 8; top: parent.top; topMargin: 8 }
                visible: passando.hovered
                width: 20; height: 20; radius: 10
                color: Qt.rgba(1, 1, 1, dedo.containsMouse ? 0.36 : 0.18)
                Repeater { model: [45, -45]; Rectangle { required property int modelData; anchors.centerIn: parent; width: 9; height: 1.6; radius: 1; rotation: modelData } }
                MouseArea { id: dedo; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: s.tirar(cartao.modelData.id) }
            }
        }
    }
    Rectangle {     // quanto falta rolar
        visible: rolagem.visible && rolagem.visibleArea.heightRatio < 1
        x: rolagem.x + rolagem.width - 3
        y: rolagem.y + rolagem.visibleArea.yPosition * rolagem.height
        width: 3; radius: 1.5
        height: rolagem.visibleArea.heightRatio * rolagem.height
        color: Qt.rgba(1, 1, 1, 0.35)
    }
}
