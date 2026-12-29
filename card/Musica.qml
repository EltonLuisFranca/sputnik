// A música na ilha: capa, faixa, andamento e controles do Spotify, por MPRIS.
import QtQuick
import QtQuick.Shapes
import Quickshell
import Quickshell.Services.Mpris
import Quickshell.Widgets
import "Entrada.js" as Entrada

Item {
    id: s
    property bool ativa: false
    property real entrada: 1
    property string comando: "spotify"      // o que roda para tocar com ele fechado
    property bool abrindo: false
    property bool falhou: false
    readonly property color cor: tocador ? tinta.cor : "#1db954"
    readonly property var tocador: {
        for (const p of Mpris.players.values)
            if (((p.identity || "") + " " + (p.desktopEntry || "")).toLowerCase().indexOf("spotify") >= 0)
                return p;
        return null;
    }
    onTocadorChanged: if (tocador) abrindo = falhou = false
    readonly property string capa: tocador ? String(tocador.trackArtUrl || "") : ""
    readonly property real duracao: tocador && tocador.length > 0 ? tocador.length : 0
    readonly property real posicao: duracao ? Math.min(duracao, tocador.position) : 0

    function hora(v) { return Math.floor(v / 60) + ":" + String(Math.floor(v % 60)).padStart(2, "0"); }

    // O MPRIS não avisa que a posição andou: é preciso perguntar.
    Timer {
        interval: 500; repeat: true; triggeredOnStart: true
        running: s.ativa && s.tocador !== null
        onTriggered: s.tocador.positionChanged()
    }
    Timer { interval: 25000; running: s.abrindo; onTriggered: { s.abrindo = false; s.falhou = true; } }

    // A cor da capa: a imagem inteira espremida em poucos pontos, com a cor mais viva reforçada.
    Canvas {
        id: tinta
        property color cor: "#3a3f4a"
        width: 6; height: 6
        opacity: 0.01
        Behavior on cor { ColorAnimation { duration: 500 } }
        Connections {
            target: s
            function onCapaChanged() { if (s.capa) tinta.loadImage(s.capa); }
        }
        Component.onCompleted: if (s.capa) loadImage(s.capa)
        onImageLoaded: requestPaint()
        onPaint: {
            if (!s.capa || !isImageLoaded(s.capa))
                return;
            const c = getContext("2d");
            c.drawImage(s.capa, 0, 0, width, height);
            const d = c.getImageData(0, 0, width, height).data;
            let melhor = null, nota = -1;
            for (let i = 0; i < d.length; i += 4) {
                const q = Qt.rgba(d[i] / 255, d[i + 1] / 255, d[i + 2] / 255, 1);
                const n = q.hslSaturation * (1 - Math.abs(q.hslLightness - 0.5));
                if (n > nota) { nota = n; melhor = q; }
            }
            if (melhor)
                cor = Qt.hsla(Math.max(0, melhor.hslHue), Math.min(0.7, melhor.hslSaturation * 1.2),
                    Math.max(0.28, Math.min(0.45, melhor.hslLightness)), 1);
        }
    }

    component Tecla: Item {
        id: t
        property string desenho
        property real tamanho: 15
        property bool cheia: false
        signal clicada()
        width: 40; height: 40
        opacity: enabled ? 1 : 0.35
        Rectangle {
            anchors.fill: parent
            radius: width / 2
            color: t.cheia ? "white" : Qt.rgba(1, 1, 1, dedo.containsMouse ? 0.14 : 0)
            scale: dedo.pressed ? 0.92 : 1
            Behavior on scale { NumberAnimation { duration: 90 } }
        }
        Shape {
            anchors.centerIn: parent
            width: 16; height: 16
            scale: t.tamanho / 16
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: -1
                fillColor: t.cheia ? "black" : "white"
                PathSvg { path: t.desenho }
            }
        }
        MouseArea { id: dedo; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: t.clicada() }
    }

    ClippingRectangle {
        id: moldura
        x: 24; y: 10
        width: 148; height: 148
        radius: 16
        scale: 0.7 + 0.3 * Entrada.pula(s.entrada, 0)
        rotation: -8 * (1 - Entrada.pula(s.entrada, 0))
        color: s.tocador ? Qt.rgba(1, 1, 1, 0.08) : "#1db954"
        Image {
            anchors.fill: parent
            source: s.capa
            sourceSize: Qt.size(296, 296)
            fillMode: Image.PreserveAspectCrop
            asynchronous: true
        }
        // Sem capa: uma nota musical.
        Shape {
            anchors.centerIn: parent
            visible: s.capa === ""
            width: 16; height: 16
            scale: 3.2
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: -1; fillColor: "white"
                PathSvg { path: "M5 2 L14 0 L14 11 A2.5 2.2 0 1 1 12.4 9 L12.4 4 L6.6 5.3 L6.6 13 A2.5 2.2 0 1 1 5 11 Z" }
            }
        }
    }

    Column {
        anchors { left: moldura.right; leftMargin: 24; right: parent.right; rightMargin: 24; verticalCenter: moldura.verticalCenter }
        visible: s.tocador === null
        opacity: Entrada.passo(s.entrada, 0.15)
        transform: Translate { x: 30 * (1 - Entrada.passo(s.entrada, 0.15)) }
        spacing: 14
        Text {
            text: s.abrindo ? "Abrindo o Spotify…" : s.falhou ? "O Spotify não abriu" : "Spotify fechado"
            color: "white"
            font { family: "Inter"; pixelSize: 18; weight: Font.Bold }
        }
        Botao {
            texto: s.falhou ? "Tentar de novo" : "Tocar"
            enabled: !s.abrindo
            fundo: "#1db954"
            onClicado: { s.abrindo = true; s.falhou = false; Quickshell.execDetached(["sh", "-c", s.comando]); }
        }
    }

    Item {
        anchors { left: moldura.right; leftMargin: 24; right: parent.right; rightMargin: 24; top: moldura.top; bottom: moldura.bottom }
        visible: s.tocador !== null
        opacity: Entrada.passo(s.entrada, 0.15)
        transform: Translate { x: 30 * (1 - Entrada.passo(s.entrada, 0.15)) }
        Text {
            id: faixa
            anchors { left: parent.left; right: parent.right; top: parent.top; topMargin: 2 }
            text: s.tocador ? s.tocador.trackTitle || "Spotify" : ""
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: "white"
            font { family: "Inter"; pixelSize: 20; weight: Font.Bold }
        }
        Text {
            anchors { left: parent.left; right: parent.right; top: faixa.bottom; topMargin: 4 }
            text: s.tocador ? [s.tocador.trackArtist, s.tocador.trackAlbum].filter(x => x).join(" · ") : ""
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: Qt.rgba(1, 1, 1, 0.65)
            font { family: "Inter"; pixelSize: 13 }
        }
        Item {
            id: trilho
            anchors { left: parent.left; right: parent.right; bottom: teclas.top; bottomMargin: 6 }
            height: 18
            component Tempo: Text {
                anchors.verticalCenter: parent.verticalCenter
                width: 44
                color: Qt.rgba(1, 1, 1, 0.75)
                font { family: "monospace"; pixelSize: 11; weight: Font.Bold }
            }
            Tempo { anchors.left: parent.left; text: s.hora(s.posicao) }
            Tempo { anchors.right: parent.right; horizontalAlignment: Text.AlignRight; text: "-" + s.hora(s.duracao - s.posicao) }
            Rectangle {
                id: linha
                anchors { left: parent.left; leftMargin: 48; right: parent.right; rightMargin: 48; verticalCenter: parent.verticalCenter }
                height: pular.containsMouse ? 6 : 4
                radius: height / 2
                color: Qt.rgba(1, 1, 1, 0.22)
                Rectangle {
                    height: parent.height; radius: parent.radius
                    width: s.duracao ? parent.width * s.posicao / s.duracao : 0
                    color: "white"
                }
            }
            MouseArea {
                id: pular
                anchors { fill: linha; topMargin: -7; bottomMargin: -7 }
                hoverEnabled: true
                enabled: s.duracao > 0 && s.tocador.canSeek
                cursorShape: Qt.PointingHandCursor
                onClicked: e => s.tocador.position = Math.max(0, Math.min(1, e.x / width)) * s.duracao
            }
        }
        Row {
            id: teclas
            anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom }
            spacing: 14
            scale: 0.6 + 0.4 * Entrada.pula(s.entrada, 0.35)
            Tecla {
                desenho: "M16 1 L8.5 8 L16 15 Z M8.5 1 L1.5 8 L8.5 15 Z M0 1 H1.8 V15 H0 Z"
                enabled: s.tocador !== null && s.tocador.canGoPrevious
                onClicada: s.tocador.previous()
            }
            Tecla {
                cheia: true
                desenho: s.tocador && s.tocador.isPlaying ? "M2.5 1 H6.5 V15 H2.5 Z M9.5 1 H13.5 V15 H9.5 Z" : "M4 0.5 L15 8 L4 15.5 Z"
                onClicada: s.tocador.togglePlaying()
            }
            Tecla {
                desenho: "M0 1 L7.5 8 L0 15 Z M7.5 1 L14.5 8 L7.5 15 Z M14.2 1 H16 V15 H14.2 Z"
                enabled: s.tocador !== null && s.tocador.canGoNext
                onClicada: s.tocador.next()
            }
        }
    }
}
