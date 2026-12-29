// O calendário na ilha: hoje em destaque, e o mês ao lado. A roda do mouse e as setas trocam de mês.
import QtQuick
import QtQuick.Shapes
import "Entrada.js" as Entrada

Item {
    id: c
    property bool ativa: false
    property real entrada: 1
    property date hoje: new Date()
    property color cor: "#3f7cf4"
    property int salto: 0           // meses de distância do atual
    onAtivaChanged: if (ativa) salto = 0

    readonly property var portugues: Qt.locale("pt_BR")
    // Só o dia: a hora muda a cada minuto, e refaria a grade à toa.
    readonly property int ano: hoje.getFullYear()
    readonly property int mes: hoje.getMonth()
    readonly property int dia: hoje.getDate()
    readonly property date primeiro: new Date(ano, mes + salto, 1)
    readonly property int semana: {
        // ISO 8601: a semana é do ano em que cai a sua quinta-feira
        const quinta = new Date(Date.UTC(ano, mes, dia));
        quinta.setUTCDate(quinta.getUTCDate() + 4 - (quinta.getUTCDay() || 7));
        return Math.ceil(((quinta - Date.UTC(quinta.getUTCFullYear(), 0, 1)) / 86400000 + 1) / 7);
    }
    // Sempre seis semanas: as setas não saem do lugar de um mês para o outro.
    readonly property var dias: {
        const a = primeiro.getFullYear(), m = primeiro.getMonth(), vazios = primeiro.getDay(), lista = [];
        for (let i = 0; i < 42; i++) {
            const d = new Date(a, m, 1 - vazios + i);
            lista.push({ numero: d.getDate(), doMes: d.getMonth() === m, folga: i % 7 === 0 || i % 7 === 6,
                hoje: d.getFullYear() === ano && d.getMonth() === mes && d.getDate() === dia });
        }
        return lista;
    }
    function maiuscula(t) { return t.charAt(0).toUpperCase() + t.slice(1); }

    component Letra: Text {
        color: "white"
        font { family: "Inter"; pixelSize: 13 }
    }
    component Seta: Item {
        id: seta
        property bool volta: false
        signal clicada()
        width: 26; height: 26
        Rectangle { anchors.fill: parent; radius: 13; color: Qt.rgba(1, 1, 1, dedo.pressed ? 0.24 : dedo.containsMouse ? 0.14 : 0) }
        Shape {
            anchors.centerIn: parent
            width: 6; height: 10
            rotation: seta.volta ? 180 : 0
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: 2; strokeColor: "white"; fillColor: "transparent"
                capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin
                PathSvg { path: "M1 1 L5 5 L1 9" }
            }
        }
        MouseArea { id: dedo; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: seta.clicada() }
    }

    WheelHandler {
        property real juntou: 0     // um touchpad manda muitos pedacinhos
        acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
        onWheel: e => {
            juntou += e.angleDelta.y;
            const passos = Math.trunc(juntou / 120);
            juntou -= passos * 120;
            c.salto -= passos;
        }
    }

    // ── hoje ──
    Column {
        anchors { left: parent.left; leftMargin: 32; verticalCenter: parent.verticalCenter }
        Letra {
            text: c.maiuscula(c.portugues.dayName(c.hoje.getDay(), Locale.LongFormat))
            font { pixelSize: 16; weight: Font.DemiBold }
        }
        Letra {
            text: c.dia
            transformOrigin: Item.Left
            scale: 0.6 + 0.4 * Entrada.pula(c.entrada, 0.05)
            font { pixelSize: 84; weight: Font.Bold; letterSpacing: -3 }
            lineHeight: 0.95
        }
        Letra { text: c.portugues.standaloneMonthName(c.mes, Locale.LongFormat) + " de " + c.ano; font.pixelSize: 14 }
        Letra { topPadding: 4; text: "Semana " + c.semana; color: Qt.rgba(1, 1, 1, 0.6); font.pixelSize: 12 }
    }

    // ── o mês ──
    Item {
        id: lado
        anchors { right: parent.right; rightMargin: 24; top: parent.top; topMargin: 10; bottom: parent.bottom }
        width: 350
        readonly property real coluna: width / 7

        Letra {
            anchors { left: parent.left; leftMargin: 18; verticalCenter: setas.verticalCenter }
            text: c.maiuscula(c.portugues.standaloneMonthName(c.primeiro.getMonth(), Locale.LongFormat)) + " " + c.primeiro.getFullYear()
            font { pixelSize: 15; weight: Font.Bold }
        }
        Row {
            id: setas
            anchors { right: parent.right; rightMargin: 10 }
            spacing: 2
            Rectangle {
                visible: c.salto !== 0
                anchors.verticalCenter: parent.verticalCenter
                width: 50; height: 22; radius: 11
                color: Qt.rgba(1, 1, 1, dedoHoje.containsMouse ? 0.26 : 0.16)
                Letra { anchors.centerIn: parent; text: "Hoje"; font { pixelSize: 11; weight: Font.DemiBold } }
                MouseArea { id: dedoHoje; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: c.salto = 0 }
            }
            Seta { volta: true; onClicada: c.salto-- }
            Seta { onClicada: c.salto++ }
        }
        Grid {
            anchors { top: setas.bottom; topMargin: 4 }
            columns: 7
            Repeater {
                model: ["D", "S", "T", "Q", "Q", "S", "S"]
                Letra {
                    required property string modelData
                    width: lado.coluna; height: 20
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    text: modelData
                    color: Qt.rgba(1, 1, 1, 0.55)
                    font { pixelSize: 11; weight: Font.DemiBold }
                }
            }
            Repeater {
                model: c.dias
                Item {
                    id: casa
                    required property var modelData
                    required property int index
                    readonly property real vez: 0.06 + (Math.floor(index / 7) + index % 7) * 0.03     // em diagonal
                    width: lado.coluna; height: 25
                    opacity: Entrada.passo(c.entrada, vez)
                    transform: Translate { y: 12 * (1 - casa.opacity) }
                    Rectangle {
                        anchors.centerIn: parent
                        visible: casa.modelData.hoje
                        width: 24; height: 24; radius: 12
                        color: "white"
                        scale: Entrada.pula(c.entrada, 0.5)
                    }
                    Letra {
                        anchors.centerIn: parent
                        text: casa.modelData.numero
                        color: casa.modelData.hoje ? Qt.darker(c.cor, 1.5)
                            : Qt.rgba(1, 1, 1, !casa.modelData.doMes ? 0.25 : casa.modelData.folga ? 0.65 : 1)
                        font.weight: casa.modelData.hoje ? Font.Bold : Font.Normal
                    }
                }
            }
        }
    }
}
