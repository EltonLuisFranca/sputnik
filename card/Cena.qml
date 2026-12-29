// O mar e a figura de partículas. Traduz o estado do assistente em luz e gesto; o desenho é feito
// na placa de vídeo pelos sombreadores de card/particulas.
import QtQuick
import Sputnik.Particulas

Item {
    id: c

    required property var modelo
    property string pasta: Qt.resolvedUrl("particulas/")
    property bool presente: false               // entra subindo do mar; sai voltando para ele
    property bool reduzir: false
    property point ponteiro: Qt.point(width / 2, height / 2)
    property color destaque: "#4cc2ff"
    readonly property bool sumiu: !presente && montagem < 0.01

    readonly property string estado: modelo.estado
    readonly property bool parado: estado === "repouso" || estado === "percebeu"
    readonly property bool dormindo: parado && (modelo.mudo || !modelo.ligado)

    // Quanto de cada estado aparece. Muda aos poucos: um se desfaz enquanto o outro surge.
    component Peso: Item {
        property bool ligado: false
        property real v: ligado ? 1 : 0
        Behavior on v { NumberAnimation { duration: 520; easing.type: Easing.InOutQuad } }
    }
    Peso { id: ouvindo; ligado: c.estado === "ouvindo" || c.modelo.ditando }
    Peso { id: pensando; ligado: c.estado === "pensando" }
    Peso { id: trabalhando; ligado: c.estado === "trabalhando" }
    Peso { id: falando; ligado: c.modelo.falando }
    Peso { id: respondendo; ligado: c.estado === "respondendo" && !c.modelo.falando }
    Peso { id: escrevendo; ligado: c.modelo.ditando }
    Peso { id: erro; ligado: c.estado === "erro" }
    Peso { id: sono; ligado: c.dormindo }

    property real montagem: presente ? 1 : 0
    Behavior on montagem { NumberAnimation { duration: c.presente ? 3200 : 1100; easing.type: Easing.InOutSine } }
    property real mare: presente ? 1 : 0
    Behavior on mare { NumberAnimation { duration: c.presente ? 1800 : 1300; easing.type: Easing.InOutSine } }

    property real tempo: 0
    property real voz: 0
    property vector3d som: Qt.vector3d(0, 0, 0)
    property real vira: 0
    property real acena: 0
    property real inclina: 0

    function media(de, ate) {
        const b = modelo.bandas || [], n = b.length;
        let soma = 0, q = 0;
        for (let i = Math.floor(de * n); i < Math.floor(ate * n); i++, q++)
            soma += b[i] || 0;
        return q ? Math.min(1, soma / q) : 0;
    }

    FrameAnimation {
        running: c.visible && !c.sumiu
        onTriggered: {
            const dt = Math.min(frameTime, 0.05);
            c.tempo += dt * (c.reduzir ? 0.25 : 1) * (1 - 0.55 * sono.v);
            const k = 1 - Math.exp(-dt / 0.07), lento = 1 - Math.exp(-dt / 0.45);
            const ativo = ouvindo.ligado ? 1 : 0;
            const g = c.media(0, 0.25) * ativo, m = c.media(0.25, 0.6) * ativo, a = c.media(0.6, 1) * ativo;
            c.som = Qt.vector3d(c.som.x + (g - c.som.x) * k, c.som.y + (m - c.som.y) * k, c.som.z + (a - c.som.z) * k);
            c.voz += (Math.min(1, Math.max(g, m, a) * 1.6) - c.voz) * k;

            // Em repouso olha para o ponteiro; pensando, olha para cima; ouvindo, inclina a cabeça.
            const olhar = c.reduzir ? 0 : (c.dormindo ? 0 : c.parado ? 1 : 0.35);
            const px = Math.max(-1, Math.min(1, (c.ponteiro.x - mar.p1.x) / Math.max(1, c.width) * 1.4));
            const py = Math.max(-1, Math.min(1, (c.ponteiro.y - figura.p1.y) / Math.max(1, c.height) * 1.4));
            const t = c.tempo;
            const alvoVira = px * 0.42 * olhar + 0.07 * Math.sin(t * 0.31) + 0.16 * Math.sin(t * 0.7) * trabalhando.v;
            const alvoAcena = py * 0.20 * olhar + 0.03 * Math.sin(t * 0.43) - 0.13 * pensando.v + 0.34 * sono.v
                + 0.05 * Math.sin(t * 2.6) * falando.v + 0.12 * escrevendo.v;
            const alvoInclina = 0.13 * ouvindo.v * (1 - escrevendo.v) + 0.07 * pensando.v + 0.02 * Math.sin(t * 0.27);
            c.vira += (alvoVira - c.vira) * lento;
            c.acena += (alvoAcena - c.acena) * lento;
            c.inclina += (alvoInclina - c.inclina) * lento;
        }
    }

    readonly property real unidade: Math.min(width * 0.36, height * 0.26)
    readonly property real queixo: height * 0.46
    readonly property color tinta: estado === "erro" ? "#ff4d5e" : ouvindo.ligado ? "#3ddc84" : destaque
    property color tintaSuave: tinta
    Behavior on tintaSuave { ColorAnimation { duration: 500 } }

    Rectangle {
        anchors.fill: parent
        opacity: c.mare
        gradient: Gradient {
            GradientStop { position: 0.0; color: "#01030a" }
            GradientStop { position: 0.47; color: "#031025" }
            GradientStop { position: 0.55; color: "#020a1c" }
            GradientStop { position: 1.0; color: "#00020a" }
        }
    }

    Pontos {
        id: mar
        anchors.fill: parent
        forma: "oceano"
        quantos: 260000
        vertices: c.pasta + "oceano.vert.qsb"
        fragmentos: c.pasta + "ponto.frag.qsb"
        p0: Qt.vector4d(c.tempo, width, height, 0.52)
        p1: Qt.vector4d(width / 2, c.queixo, c.unidade, c.montagem)
        p2: Qt.vector4d(c.tintaSuave.r, c.tintaSuave.g, c.tintaSuave.b, 0.5 * Math.max(ouvindo.v, erro.v))
        p3: Qt.vector4d(0.6 * c.voz + 0.25 * falando.v, c.mare, 0, 0)
    }
    Pontos {
        id: figura
        anchors.fill: parent
        forma: "figura"
        quantos: 200000
        vertices: c.pasta + "figura.vert.qsb"
        fragmentos: c.pasta + "ponto.frag.qsb"
        p0: Qt.vector4d(c.tempo, width, height, 0)
        p1: Qt.vector4d(width / 2, c.queixo, c.unidade, c.montagem)
        p2: Qt.vector4d(c.tintaSuave.r, c.tintaSuave.g, c.tintaSuave.b, 1 - 0.6 * sono.v)
        p3: Qt.vector4d(c.vira, c.acena, c.inclina, Math.sin(c.tempo * 1.25))
        p4: Qt.vector4d(ouvindo.v, c.voz, pensando.v, trabalhando.v)
        p5: Qt.vector4d(falando.v, respondendo.v, escrevendo.v, erro.v)
        p6: Qt.vector4d(c.som.x, c.som.y, c.som.z, sono.v)
    }
}
