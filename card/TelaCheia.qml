// Modo tela cheia: a cena de partículas num monitor inteiro. O card some enquanto ela está aberta.
// Não recebe o teclado. A cena só existe enquanto está aberta, para devolver a memória de vídeo.
import QtQuick
import Quickshell
import Quickshell.Wayland

Scope {
    id: raiz

    required property var modelo
    required property var tela
    property bool reduzir: false
    property point ponteiro                     // posição no conjunto de monitores
    readonly property string situacao: !viva ? "fechada" : cena.status === Loader.Error ? "sem partículas" : "aberta em " + (tela ? tela.name : "?")
    readonly property bool aberta: viva && quer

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

        Item {
            id: palco
            anchors.fill: parent
            readonly property real escala: Math.max(0.8, Math.min(width, height) / 1300)

            Loader {
                id: cena
                anchors.fill: parent
                onLoaded: {
                    item.reduzir = Qt.binding(() => raiz.reduzir);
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

            // Aqui a conversa é só por voz: nada é escrito, a não ser no modo debug. Clicar na figura é o jeito de falar sem chamar.
            MouseArea {
                anchors.fill: parent
                onClicked: raiz.modelo.enviar({ t: "ouvir" })
            }

            Loader {
                active: raiz.modelo.debug && raiz.quer
                anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 28 * palco.escala }
                width: Math.min(parent.width * 0.92, 1240 * palco.escala)
                sourceComponent: Debug { modelo: raiz.modelo; escala: palco.escala; alturaMaxima: palco.height * 0.36 }
            }

            Parar {
                anchors { verticalCenter: fechar.verticalCenter; right: fechar.left; rightMargin: 8 * palco.escala }
                width: 34 * palco.escala; height: width
                visible: raiz.modelo.ocupado
                onClicado: raiz.modelo.parar()
            }

            // ── fechar ──
            Item {
                id: fechar
                anchors { top: parent.top; right: parent.right; margins: 20 * palco.escala }
                width: 44 * palco.escala; height: width
                Repeater {
                    model: [45, -45]
                    Rectangle {
                        required property int modelData
                        anchors.centerIn: parent
                        width: fechar.width * 0.36; height: 1.6 * palco.escala; radius: height / 2; rotation: modelData
                        antialiasing: true
                        color: toque.containsMouse ? "#8a94a3" : "#39414d"
                        Behavior on color { ColorAnimation { duration: 180 } }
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
