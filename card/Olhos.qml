// Dois olhinhos em pé, sem pupila: deslizam na direção do ponteiro e piscam de vez em quando.
import QtQuick

Item {
    id: o
    property point alvo              // ponteiro, nas coordenadas da superfície
    property point centro            // meio do card, nas mesmas coordenadas
    property bool acordado: true
    property bool reduzir: false
    property real abertura: 1
    property real abrindo: 1
    property color cor: "white"

    readonly property real dx: alvo.x - centro.x
    readonly property real dy: alvo.y - centro.y
    readonly property real dist: Math.hypot(dx, dy)
    // perto do card o olhar se move aos poucos; longe, vai até o limite
    readonly property real forca: dist > 0 && acordado ? Math.min(1, dist / 500) / dist : 0

    Row {
        spacing: 8
        x: -width / 2 + o.dx * o.forca * 8
        y: -height / 2 + (o.acordado ? o.dy * o.forca * 3 : 0)
        Behavior on x { NumberAnimation { duration: 350; easing.type: Easing.OutQuad } }
        Behavior on y { NumberAnimation { duration: 350; easing.type: Easing.OutQuad } }
        Repeater {
            model: 2
            Rectangle {
                width: 7; height: 12; radius: 3.5
                color: o.acordado ? o.cor : "#6a6a72"
                Behavior on color { ColorAnimation { duration: 250 } }
                // dormindo, quando não há cérebro ligado
                transform: Scale { origin.y: 6; yScale: o.acordado ? Math.max(0.1, o.abertura * o.abrindo) : 0.25 }
            }
        }
    }

    Timer {
        running: o.visible && o.acordado && !o.reduzir
        repeat: true
        interval: 4200
        onTriggered: { piscar.start(); interval = 2500 + Math.random() * 5000; }
    }
    SequentialAnimation {
        id: piscar
        NumberAnimation { target: o; property: "abertura"; to: 0.1; duration: 70 }
        NumberAnimation { target: o; property: "abertura"; to: 1; duration: 120 }
    }
}
