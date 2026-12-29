// Conteúdo de um estado: entra depois que a forma começou a abrir, sai antes de ela fechar.
import QtQuick

Item {
    id: v
    property bool ativa: false
    property bool reduzir: false
    anchors.fill: parent
    anchors.topMargin: parent ? parent.cabeca : 0     // na ilha, a primeira faixa é o cabeçalho
    anchors.bottomMargin: parent ? parent.moldura : 0
    opacity: 0
    visible: opacity > 0
    enabled: ativa

    states: State {
        name: "ativa"
        when: v.ativa
        PropertyChanges { v.opacity: 1 }
    }
    transitions: [
        Transition {
            to: "ativa"
            SequentialAnimation {
                PauseAnimation { duration: v.reduzir ? 0 : 110 }
                NumberAnimation { property: "opacity"; duration: v.reduzir ? 80 : 180; easing.type: Easing.OutQuad }
            }
        },
        Transition {
            from: "ativa"
            NumberAnimation { property: "opacity"; duration: 80 }
        }
    ]
}
