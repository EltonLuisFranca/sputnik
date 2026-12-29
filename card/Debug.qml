// Modo debug da tela cheia: em que estado está, o que entendeu, o que está fazendo e o que respondeu.
import QtQuick

Rectangle {
    id: d

    required property var modelo
    property real escala: 1
    property real alturaMaxima: 600

    readonly property var nomes: ({
        repouso: "parado", percebeu: "ouvi uma voz, conferindo se é comigo", ouvindo: "ouvindo você", pensando: "pensando",
        trabalhando: "trabalhando numa tarefa", respondendo: "respondendo", confirmar: "esperando sua autorização no card", erro: "erro"
    })
    readonly property string estado: modelo.estado
    readonly property string situacao: !modelo.ligado ? "sem conexão com o cérebro"
        : estado === "repouso" && modelo.mudo ? "microfone mudo"
        : modelo.ditando ? "ditado" : modelo.falando ? "falando" : modelo.janela && estado === "repouso" ? "pode falar sem chamar" : nomes[estado] || estado

    // Há quanto tempo está assim, e quanto levou a última resposta.
    property double desde: Date.now()
    property double agora: Date.now()
    property double pediuEm: 0
    property real demorou: 0
    onSituacaoChanged: desde = agora = Date.now()
    Timer { running: d.visible; repeat: true; interval: 100; onTriggered: d.agora = Date.now() }
    Connections {
        target: d.modelo
        function onPedidoChanged() { if (d.modelo.pedido) { d.pediuEm = Date.now(); d.demorou = 0; } }
        function onRespostaChanged() { if (d.modelo.resposta && d.pediuEm && !d.demorou) d.demorou = (Date.now() - d.pediuEm) / 1000; }
    }
    function segundos(s) { return s.toFixed(1).replace(".", ",") + " s"; }

    implicitHeight: corpo.implicitHeight + 36 * escala
    height: Math.min(implicitHeight, alturaMaxima)
    radius: 18 * escala
    color: "#b8020812"
    border { width: 1; color: "#1affffff" }
    clip: true

    component Linha: Row {
        id: linha
        property string rotulo
        property string valor
        property color cor: "#e8eef6"
        property int maximo: 4
        width: parent.width
        spacing: 14 * d.escala
        Text {
            width: 118 * d.escala
            text: linha.rotulo
            color: "#6f7f93"
            font.pixelSize: 17 * d.escala
            topPadding: 3 * d.escala
            horizontalAlignment: Text.AlignRight
        }
        Text {
            width: parent.width - 132 * d.escala
            text: linha.valor
            textFormat: Text.PlainText
            color: linha.cor
            font.pixelSize: 21 * d.escala
            wrapMode: Text.Wrap
            maximumLineCount: linha.maximo
            elide: Text.ElideRight
        }
    }

    Column {
        id: corpo
        anchors { left: parent.left; right: parent.right; top: parent.top; margins: 18 * d.escala }
        spacing: 10 * d.escala

        Linha {
            rotulo: "Agora"
            valor: d.situacao + "  ·  " + d.segundos(Math.max(0, d.agora - d.desde) / 1000)
            cor: d.estado === "erro" || !d.modelo.ligado ? "#ff8f9a" : d.estado === "ouvindo" ? "#8ff0ba" : "#ffffff"
        }
        Linha {
            visible: d.estado === "ouvindo" || d.modelo.parcial !== ""
            rotulo: "Ouvindo"
            valor: d.modelo.parcial || "…"
            cor: "#8ff0ba"
        }
        Linha {
            visible: d.modelo.pedido !== ""
            rotulo: "Entendi"
            valor: d.modelo.pedido
        }
        Linha {
            visible: d.modelo.resposta !== "" && !d.modelo.esperando
            rotulo: "Resposta"
            valor: d.modelo.resposta + (d.demorou ? "  (" + d.segundos(d.demorou) + ")" : "")
            maximo: 7
        }
        Linha {
            visible: d.estado === "erro" && d.modelo.erroTexto !== ""
            rotulo: "Erro"
            valor: d.modelo.erroTexto
            cor: "#ff8f9a"
        }
        Rectangle { visible: d.modelo.passos.count > 0; width: parent.width; height: 1; color: "#16ffffff" }
        Repeater {
            model: d.modelo.passos
            Text {
                required property string hora
                required property string texto
                width: corpo.width
                text: hora + "  " + texto
                textFormat: Text.PlainText
                color: "#93a4b8"
                font { family: "monospace"; pixelSize: 15 * d.escala }
                wrapMode: Text.Wrap
                maximumLineCount: 2
                elide: Text.ElideRight
            }
        }
    }
}
