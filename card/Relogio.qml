// Mostrador: ponteiro girando no cronômetro, anel que esvazia na contagem regressiva.
import QtQuick
import QtQuick.Shapes

Item {
    id: r
    property color cor: "#63e6be"
    property real decorrido: 0      // segundos
    property real duracao: 0        // 0: cronômetro
    property bool pausado: false
    implicitWidth: 20
    implicitHeight: 20
    opacity: pausado ? 0.5 : 1

    readonly property real parte: duracao > 0 ? Math.max(0, 1 - decorrido / duracao) : (decorrido % 60) / 60
    readonly property real angulo: (duracao > 0 ? 1 - parte : parte) * 2 * Math.PI

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Qt.alpha(r.cor, 0.22); strokeWidth: 2.4; fillColor: "transparent"
            PathAngleArc { centerX: r.width / 2; centerY: r.height / 2; radiusX: r.width / 2 - 1.5; radiusY: radiusX; startAngle: 0; sweepAngle: 360 }
        }
        ShapePath {
            strokeColor: r.cor; strokeWidth: 2.4; fillColor: "transparent"; capStyle: ShapePath.RoundCap
            PathAngleArc { centerX: r.width / 2; centerY: r.height / 2; radiusX: r.width / 2 - 1.5; radiusY: radiusX; startAngle: -90; sweepAngle: 360 * r.parte }
        }
        ShapePath {
            strokeColor: r.cor; strokeWidth: 1.8; fillColor: "transparent"; capStyle: ShapePath.RoundCap
            startX: r.width / 2; startY: r.height / 2
            PathLine {
                x: r.width / 2 + Math.sin(r.angulo) * r.width * 0.24
                y: r.height / 2 - Math.cos(r.angulo) * r.height * 0.24
            }
        }
    }
}
