// Uma tarefa: anel de progresso, ou arco girando quando o progresso é desconhecido.
import QtQuick
import QtQuick.Shapes

Item {
    id: b
    property string situacao: "rodando"
    property real progresso: -1
    property real giro: 0
    property color cor: "white"
    signal clicada()
    implicitWidth: 18
    implicitHeight: 18

    readonly property bool rodando: situacao === "rodando"
    readonly property color corAtual: situacao === "falhou" ? "#ff453a" : cor

    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Qt.alpha(b.corAtual, 0.25); strokeWidth: 2; fillColor: "transparent"
            PathAngleArc { centerX: b.width / 2; centerY: b.height / 2; radiusX: b.width / 2 - 1.5; radiusY: radiusX; startAngle: 0; sweepAngle: 360 }
        }
        ShapePath {
            strokeColor: b.corAtual; strokeWidth: 2; fillColor: "transparent"; capStyle: ShapePath.RoundCap
            PathAngleArc {
                centerX: b.width / 2; centerY: b.height / 2; radiusX: b.width / 2 - 1.5; radiusY: radiusX
                startAngle: b.rodando && b.progresso < 0 ? b.giro : -90
                sweepAngle: !b.rodando ? 360 : b.progresso < 0 ? 90 : 360 * Math.min(1, b.progresso)
            }
        }
    }
    Rectangle {
        anchors.centerIn: parent
        width: 6; height: 6; radius: 3
        color: b.corAtual
        opacity: b.rodando ? 0.5 : 1
    }
    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: b.clicada() }
}
