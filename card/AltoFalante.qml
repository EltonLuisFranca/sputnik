import QtQuick
import QtQuick.Shapes

Item {
    id: a
    property color cor: "white"
    property real nivel: 1      // 0 a 1: quantas ondinhas aparecem
    property bool mudo: false
    implicitWidth: 18
    implicitHeight: 18
    component Traco: ShapePath {
        strokeWidth: 1.6; fillColor: "transparent"; capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin
    }
    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        Traco { strokeColor: a.cor; PathSvg { path: "M2.5 7 h2.6 l3.9 -3.2 v10.4 l-3.9 -3.2 h-2.6 z" } }
        Traco { strokeColor: !a.mudo && a.nivel > 0.02 ? a.cor : "transparent"; PathSvg { path: "M11.6 6.8 a3.2 3.2 0 0 1 0 4.4" } }
        Traco { strokeColor: !a.mudo && a.nivel > 0.5 ? a.cor : "transparent"; PathSvg { path: "M13.8 4.6 a6.2 6.2 0 0 1 0 8.8" } }
        Traco { strokeColor: a.mudo ? a.cor : "transparent"; PathSvg { path: "M12 7 l4 4 M16 7 l-4 4" } }
    }
}
