import QtQuick

Rectangle {
    id: b
    property string texto: ""
    property color fundo: Qt.rgba(1, 1, 1, 0.12)
    property color corTexto: "white"
    signal clicado()
    implicitWidth: rotulo.implicitWidth + 28
    implicitHeight: 32
    radius: height / 2
    color: area.containsMouse && enabled ? Qt.lighter(fundo, 1.25) : fundo
    opacity: enabled ? 1 : 0.4
    Text {
        id: rotulo
        anchors.centerIn: parent
        text: b.texto
        textFormat: Text.PlainText
        color: b.corTexto
        font { family: "Inter"; pixelSize: 13; weight: Font.DemiBold }
    }
    MouseArea { id: area; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: b.clicado() }
}
