import QtQuick
import QtQuick.Shapes

Item {
    id: i
    property color cor: "white"
    property bool cortado: false
    implicitWidth: 16
    implicitHeight: 16
    Shape {
        width: 16
        height: 16
        scale: i.width / 16
        transformOrigin: Item.TopLeft
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: i.cor; strokeWidth: 1.5; fillColor: "transparent"; capStyle: ShapePath.RoundCap
            PathSvg { path: "M8 1.8 a2.2 2.2 0 0 1 2.2 2.2 v3.6 a2.2 2.2 0 0 1 -4.4 0 v-3.6 a2.2 2.2 0 0 1 2.2 -2.2 M3.6 7.4 a4.4 4.4 0 0 0 8.8 0 M8 11.8 v2.6" }
        }
        ShapePath {
            strokeColor: i.cortado ? i.cor : "transparent"; strokeWidth: 1.5; fillColor: "transparent"; capStyle: ShapePath.RoundCap
            PathSvg { path: "M2.2 1.8 L13.8 14.2" }
        }
    }
}
