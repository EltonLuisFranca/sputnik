// Conteúdo de um estado: entra depois que a forma começou a abrir, sai antes de ela fechar.
import QtQuick
import QtQuick.Effects
import "Entrada.js" as Entrada

Item {
    id: v
    property bool ativa: false
    property bool reduzir: false
    property real entrada: 1        // 0 a 1 enquanto o conteúdo chega; as páginas usam para entrar em sequência
    readonly property real chegou: parent && parent.ilha ? Entrada.passo(entrada, 0) : 1
    anchors.fill: parent
    anchors.topMargin: parent ? parent.cabeca : 0     // na ilha, a primeira faixa é o cabeçalho
    anchors.bottomMargin: parent ? parent.moldura : 0
    opacity: 0
    visible: opacity > 0
    enabled: ativa
    transform: [
        Scale { origin.x: v.width / 2; xScale: 0.95 + 0.05 * v.chegou; yScale: xScale },
        Translate { y: -14 * (1 - v.chegou) }
    ]
    layer.enabled: v.chegou < 1 && opacity > 0      // entra desfocado e ganha foco
    layer.effect: MultiEffect { blurEnabled: true; blurMax: 24; blur: 1 - v.chegou }

    states: State {
        name: "ativa"
        when: v.ativa
        PropertyChanges { v.opacity: 1 }
    }
    transitions: [
        Transition {
            to: "ativa"
            SequentialAnimation {
                PropertyAction { target: v; property: "entrada"; value: v.reduzir ? 1 : 0 }
                PauseAnimation { duration: v.reduzir ? 0 : 110 }
                ParallelAnimation {
                    NumberAnimation { property: "opacity"; duration: v.reduzir ? 80 : 180; easing.type: Easing.OutQuad }
                    NumberAnimation { target: v; property: "entrada"; to: 1; duration: v.reduzir ? 0 : 850 }
                }
            }
        },
        Transition {
            from: "ativa"
            NumberAnimation { property: "opacity"; duration: 80 }
        }
    ]
}
