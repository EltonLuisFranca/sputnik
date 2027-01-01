// O lado esquerdo da ilha: olhos grandes, o que ele está fazendo e há quanto tempo.
import QtQuick
import "Entrada.js" as Entrada

Item {
    id: r
    required property var modelo
    property bool ativa: false
    property bool reduzir: false
    property real entrada: 1
    property point ponteiro             // nas mesmas coordenadas de `centro`
    property point centro
    property color destaque: "#4cc2ff"
    property color ouvindo: "#3ddc84"
    property color perigo: "#ff453a"

    readonly property bool ouve: modelo.estado === "ouvindo"
    readonly property color cor: !modelo.ligado ? "#6a6a72" : modelo.estado === "erro" ? perigo : ouve || modelo.janela ? ouvindo
        : modelo.falando ? "#a06bff" : modelo.ocupado ? destaque : "white"
    readonly property string dizer: modelo.trocando === "ligando" ? "LIGANDO" : modelo.trocando === "desligando" ? "DESLIGANDO"
        : !modelo.ligado ? "DESLIGADO" : modelo.estado === "confirmar" ? "CONFIRMAR"
        : ouve ? "OUVINDO" : modelo.falando ? "FALANDO" : modelo.estado === "pensando" ? "PENSANDO"
        : modelo.rodando > 0 ? "TRABALHANDO" : modelo.ocupado ? "RESPONDENDO" : modelo.janela ? "PODE FALAR"
        : modelo.mudo ? "MUDO" : "PRONTO"

    property real desde: 0
    property real agora: 0
    readonly property bool ocupado: modelo.ocupado
    onOcupadoChanged: if (ocupado) desde = agora = Date.now()
    Timer { interval: 500; repeat: true; running: r.ativa && r.ocupado; triggeredOnStart: true; onTriggered: r.agora = Date.now() }
    readonly property int segundos: Math.max(0, Math.floor((agora - desde) / 1000))

    Olhos {
        x: r.width / 2
        y: 62
        scale: 3.4 * (0.6 + 0.4 * Entrada.pula(r.entrada, 0))
        abrindo: Entrada.pula(r.entrada, 0.15)       // acorda: os olhos se abrem
        visible: opacity > 0
        opacity: r.ouve && r.modelo.voz ? 0 : 1
        Behavior on opacity { NumberAnimation { duration: 150 } }
        alvo: r.ponteiro
        centro: r.centro
        acordado: r.modelo.ligado
        cor: r.cor
        reduzir: r.reduzir
    }
    Onda {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 34
        height: 56
        faixas: 9
        larguraBarra: 4
        espaco: 3
        cor: r.ouvindo
        alvo: r.modelo.bandas
        ativa: r.ativa && r.ouve && r.modelo.voz
        opacity: r.ouve && r.modelo.voz ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: 150 } }
    }
    Column {
        anchors.horizontalCenter: parent.horizontalCenter
        y: 104
        spacing: 6
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            visible: r.ocupado
            text: Math.floor(r.segundos / 60) + ":" + String(r.segundos % 60).padStart(2, "0")
            color: "white"
            font { family: "monospace"; pixelSize: 22; weight: Font.Bold }
        }
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 7
            Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 7; height: 7; radius: 1.5; color: r.cor }
            Text {
                text: r.dizer
                color: Qt.rgba(1, 1, 1, 0.75)
                font { family: "monospace"; pixelSize: 11; weight: Font.Bold; letterSpacing: 1.5 }
            }
        }
    }
}
