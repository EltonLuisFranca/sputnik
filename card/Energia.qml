// O símbolo de ligar e desligar.
import QtQuick
import QtQuick.Shapes

Item {
    id: i
    property color cor: "white"
    implicitWidth: 16
    implicitHeight: 16
    Shape {
        width: 16
        height: 16
        scale: i.width / 16
        transformOrigin: Item.TopLeft
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: i.cor; strokeWidth: 1.6; fillColor: "transparent"; capStyle: ShapePath.RoundCap
            PathSvg { path: "M8 2 V7.6 M4.7 4.2 A5.2 5.2 0 1 0 11.3 4.2" }
        }
    }
}
