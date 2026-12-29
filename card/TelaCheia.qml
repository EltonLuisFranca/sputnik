// Modo tela cheia: a cena de partículas num monitor inteiro, com o pedido e a resposta embaixo.
// Não recebe o teclado. A cena só existe enquanto está aberta, para devolver a memória de vídeo.
import QtQuick
import Quickshell
import Quickshell.Wayland

Scope {
    id: raiz

    required property var modelo
    required property var tela
    property color destaque: "#4cc2ff"
    property bool reduzir: false
    property point ponteiro                     // posição no conjunto de monitores
    readonly property string situacao: !viva ? "fechada" : cena.status === Loader.Error ? "sem partículas" : "aberta em " + (tela ? tela.name : "?")
    signal abriu()

    readonly property bool quer: modelo.telaCheia && tela !== null
    property bool viva: false
    onVivaChanged: {
        if (viva)
            cena.setSource("Cena.qml", { modelo: raiz.modelo, pasta: "file://" + Quickshell.shellPath("particulas/") });
        else
            cena.source = "";
    }
    onQuerChanged: {
        if (quer)
            viva = true;
        else if (cena.status !== Loader.Ready)
            viva = false;
    }

    PanelWindow {
        id: j

        screen: raiz.tela
        visible: raiz.viva
        color: "black"
        exclusionMode: ExclusionMode.Ignore
        anchors { top: true; bottom: true; left: true; right: true }
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.namespace: "sputnik-tela-cheia"
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        onVisibleChanged: if (visible) raiz.abriu()
        onScreenChanged: if (visible) raiz.abriu()

        Item {
            id: palco
            anchors.fill: parent
            readonly property real escala: Math.max(0.8, Math.min(width, height) / 1300)

            Loader {
                id: cena
                anchors.fill: parent
                onLoaded: {
                    item.reduzir = Qt.binding(() => raiz.reduzir);
                    item.destaque = Qt.binding(() => raiz.destaque);
                    item.ponteiro = Qt.binding(() => raiz.tela
                        ? Qt.point(raiz.ponteiro.x - raiz.tela.x, raiz.ponteiro.y - raiz.tela.y) : Qt.point(0, 0));
                    item.presente = Qt.binding(() => raiz.quer);
                }
            }
            Connections {
                target: cena.item
                function onSumiuChanged() { if (cena.item.sumiu && !raiz.quer) raiz.viva = false; }
            }
            Text {
                visible: cena.status === Loader.Error
                anchors.centerIn: parent
                color: "#8fa3b8"
                font.pixelSize: 20 * palco.escala
                horizontalAlignment: Text.AlignHCenter
                text: "As partículas ainda não foram compiladas.\nRode sistema/compilar-particulas."
            }

            // ── o que foi dito ──
            Column {
                id: textos
                readonly property var m: raiz.modelo
                readonly property bool ouvindo: m.estado === "ouvindo"
                readonly property string dito: ouvindo ? m.parcial : m.pedido
                readonly property string resposta: m.estado === "erro" ? m.erroTexto : ouvindo ? "" : m.resposta
                readonly property bool aVista: ouvindo || ["pensando", "trabalhando", "respondendo", "confirmar", "erro"].indexOf(m.estado) >= 0

                anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: parent.height * 0.07 }
                width: Math.min(parent.width * 0.82, 980 * palco.escala)
                spacing: 18 * palco.escala
                opacity: aVista && raiz.quer ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: 450 } }

                Text {
                    width: parent.width
                    visible: text !== ""
                    text: textos.ouvindo && !textos.dito ? "Ouvindo…" : textos.dito
                    textFormat: Text.PlainText
                    color: textos.ouvindo ? "#d8f7e6" : "#8fa9c4"
                    font.pixelSize: (textos.ouvindo ? 34 : 24) * palco.escala
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.Wrap
                    maximumLineCount: 3
                    elide: Text.ElideRight
                    style: Text.Outline; styleColor: "#c0000814"
                }
                // Resposta comprida: acompanha o fim enquanto chega. O texto todo fica no card.
                Item {
                    width: parent.width
                    height: Math.min(fala.implicitHeight, palco.height * 0.24)
                    visible: fala.text !== ""
                    clip: true
                    Text {
                        id: fala
                        width: parent.width
                        anchors.bottom: raiz.modelo.respostaPronta ? undefined : parent.bottom
                        anchors.top: raiz.modelo.respostaPronta ? parent.top : undefined
                        text: textos.resposta
                        textFormat: Text.PlainText
                        color: raiz.modelo.estado === "erro" ? "#ffb3bb" : "#eef6ff"
                        font.pixelSize: (text.length > 420 ? 24 : text.length > 160 ? 30 : 38) * palco.escala
                        lineHeight: 1.18
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.Wrap
                        style: Text.Outline; styleColor: "#c0000814"
                    }
                }
            }

            // ── fechar: aparece quando o mouse mexe aqui ──
            HoverHandler { id: passa; onPointChanged: { fechar.aceso = true; apaga.restart(); } }
            Timer { id: apaga; interval: 2200; onTriggered: fechar.aceso = false }
            Rectangle {
                id: fechar
                property bool aceso: false
                anchors { top: parent.top; right: parent.right; margins: 28 * palco.escala }
                width: 46 * palco.escala; height: width; radius: width / 2
                color: toque.containsMouse ? "#40ffffff" : "#1cffffff"
                opacity: (aceso && passa.hovered) || cena.status === Loader.Error ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: 250 } }
                Repeater {
                    model: [45, -45]
                    Rectangle {
                        required property int modelData
                        anchors.centerIn: parent
                        width: parent.width * 0.42; height: 2; radius: 1; rotation: modelData; color: "white"
                    }
                }
                MouseArea {
                    id: toque
                    anchors.fill: parent
                    hoverEnabled: true
                    onClicked: {
                        raiz.modelo.telaCheia = false;      // fecha mesmo sem o cérebro
                        raiz.modelo.enviar({ t: "tela_cheia", ligado: false });
                    }
                }
            }
        }
    }
}
