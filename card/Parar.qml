// Para o que ele está fazendo agora: pedido, tarefas e fala. O microfone continua como estava.
import QtQuick

Rectangle {
    id: p
    signal clicado()
    implicitWidth: 26
    implicitHeight: 26
    radius: height / 2
    color: area.containsMouse ? "#ff453a" : Qt.rgba(1, 0.27, 0.23, 0.3)
    Rectangle {
        anchors.centerIn: parent
        width: Math.round(p.width * 0.36); height: width; radius: width * 0.2
        color: "white"
    }
    MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: p.clicado() }
}
