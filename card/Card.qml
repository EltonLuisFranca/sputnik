// A pílula: forma, posição, arraste e o conteúdo de cada estado.
import QtQuick
import QtQuick.Controls.Basic
import Quickshell
import Quickshell.Widgets

Rectangle {
    id: card

    required property var modelo
    property color destaque: "#4cc2ff"
    property bool reduzir: false
    property string fundo: "grade"      // ou "malha"
    property real areaL: 0
    property real areaA: 0
    property string nomeMonitor: ""
    property var guardada: null
    property bool variosMonitores: false
    property int barra: 0             // altura da barra de onde o card desce. 0: flutua
    property bool telaOcupada: false  // janela em tela cheia: a barra não está à vista
    property int larguraBarra: 0      // da parte da barra que a ilha cobre: é desse tamanho que ela nasce
    property color corBarra: "black"
    property color corIlha: "#d97757"
    property color corCalendario: "#3f7cf4"
    property color corNotificacoes: "#8b5cf6"
    property alias notificacoes: notificacoes
    property var extras: []           // páginas da própria pessoa: [{ nome, arquivo, icone, cor }]. Veja docs/03-arquitetura.md
    property string comandoMusica: "spotify"
    property point ponteiro           // posição do mouse na superfície

    signal solto(real cx, real cy, bool embaixo)
    signal soltoFora(real x, real y)
    signal outroMonitor()

    readonly property color perigo: "#ff453a"
    readonly property color corViva: ilha ? "#ffd9c2" : destaque      // o azul brigaria com o degradê da ilha
    readonly property color corRelogio: "#63e6be"
    readonly property color corOuvindo: "#3ddc84"     // verde: ele sabe que é com ele
    readonly property color apagado: Qt.rgba(1, 1, 1, 0.55)
    readonly property string fonte: "Inter"

    // ── o que mostrar ──
    property bool aberto: false
    readonly property string estado: modelo.estado
    readonly property string vista: {
        if (estado === "confirmar" && modelo.confirmacao)
            return "confirmar";
        if (estado === "ouvindo" && ilha && aberto && !modelo.ditando)
            return aba === "sputnik" ? "painel" : aba;
        if (estado === "ouvindo" || estado === "erro")
            return estado;
        if (mostrandoVolume)
            return "volume";
        if (ilha && aberto && aba !== "sputnik")
            return aba;
        if (aberto || estado === "respondendo" || (estado === "pensando" && mostrarPedido))
            return "painel";
        if (estado === "pensando" || estado === "trabalhando" || estado === "percebeu")
            return estado;
        if (modelo.relogios.count > 0)
            return "relogio";
        return modelo.mudo ? "mudo" : "repouso";
    }

    // Pedido por voz: se a resposta não vem logo, abre com o que ele ouviu e o carregando. A espera
    // evita abrir o painel para ajustes rápidos, como o volume.
    property bool mostrarPedido: false
    readonly property bool aguardandoResposta: modelo.esperando && estado === "pensando"
    onAguardandoRespostaChanged: if (!aguardandoResposta) mostrarPedido = false
    Timer { interval: 900; running: card.aguardandoResposta; onTriggered: card.mostrarPedido = true }

    // Terminou de falar: a onda dá lugar ao carregando. Se voltar a falar, a onda volta.
    property bool jaFalou: false
    readonly property bool transcrevendo: vista === "ouvindo" && jaFalou && !modelo.voz
    readonly property bool falandoAgora: vista === "ouvindo" && modelo.voz
    onFalandoAgoraChanged: if (falandoAgora) jaFalou = true
    onVistaChanged: {
        if (vista !== "ouvindo")
            jaFalou = false;
        if (comTeclado && (pagina || vista === "painel"))
            pegarTeclado();     // trocou de aba: as teclas vão para a nova
    }

    // Na barra: o que cabe nela aparece lá, e o card some. Quando há o que ler ou responder, a própria barra
    // parece crescer: a ilha nasce em cima dela, colada no topo e do mesmo tamanho.
    readonly property bool encaixado: barra > 0
    readonly property bool ilha: encaixado && !telaOcupada
    readonly property int cabeca: ilha ? barra : 0
    readonly property int moldura: ilha ? 8 : 0      // o preto em volta do quadro colorido
    readonly property int larguraIlha: Math.max(620, larguraBarra + 24)
    readonly property int larguraRosto: larguraIlha - 436
    property string aba: "sputnik"          // ou uma das páginas
    readonly property var paginas: ["musica", "calendario", "notificacoes"].concat(extras.map(e => e.nome))
    readonly property int qualExtra: extras.findIndex(e => e.nome === vista)
    readonly property var vistaExtra: qualExtra >= 0 && qualExtra < vistasExtras.count ? vistasExtras.itemAt(qualExtra) : null
    readonly property var paginaExtra: vistaExtra ? vistaExtra.item : null
    readonly property bool pagina: paginas.indexOf(vista) >= 0
    readonly property bool naBarra: ilha && (vista === "ouvindo" ? !modelo.parcial && !modelo.ditando
        : ["repouso", "mudo", "percebeu", "pensando", "trabalhando", "relogio"].indexOf(vista) >= 0)
    opacity: naBarra ? 0 : 1
    visible: opacity > 0
    // Ao fechar, primeiro encolhe até o tamanho da barra; só então some, e a troca não se nota.
    // A espera sai do valor de destino: olhando `naBarra`, ela ainda via o estado anterior, e a ilha crescia invisível.
    Behavior on opacity {
        id: sumir
        SequentialAnimation {
            PauseAnimation { duration: sumir.targetValue === 0 && !card.reduzir ? 260 : 0 }
            NumberAnimation { duration: sumir.targetValue === 0 ? 70 : 40 }
        }
    }

    readonly property bool mouseDentro: ponteiro.x >= x - 6 && ponteiro.x < x + width + 6 && ponteiro.y < y + height + 6
    // Só o teclado segura a ilha aberta, e um clique fora o tira dela. Se ele se foi por outro motivo (um erro que
    // passou por cima), ela fecha quando o mouse sai, para nunca ficar presa.
    Timer {
        interval: 350
        running: card.ilha && card.aberto && !card.comTeclado && !card.mouseDentro
        onTriggered: card.aberto = false
    }

    // ── tamanho ──
    readonly property var alvo: {
        if (naBarra)
            return [larguraBarra || 420, barra];
        const m = medida;
        if (!ilha)
            return m;
        if (vistaExtra)
            return [vistaExtra.largura, cabeca + moldura + vistaExtra.altura];
        if (!compacta)
            return [larguraIlha, cabeca + moldura + (vista === "musica" ? 168 : vista === "calendario" ? 220
                : vista === "notificacoes" ? notificacoes.alturaIdeal : Math.max(176, m[1]))];
        return [Math.max(larguraBarra, m[0]), cabeca + moldura + m[1]];
    }
    readonly property var medida: {
        switch (vista) {
        case "percebeu": return [150, 34];
        case "ouvindo": return modelo.ditando ? [380, modelo.parcial ? 100 : 78] : [300, modelo.parcial ? 78 : 56];
        case "pensando": return [120, 40];
        case "trabalhando": return [Math.max(200, 84 + Math.min(6, modelo.tarefas.count) * 26), 40];
        case "painel": return [420, Math.min(480, painel.alturaIdeal)];
        case "confirmar": return [420, Math.min(480, confirmar.alturaIdeal)];
        case "erro": return [340, 72];
        case "volume": return [280, 44];
        case "relogio": return [Math.min(320, Math.max(220, medidaNome.advanceWidth + 170)), 44];
        }
        return [120, 34];
    }
    width: Math.min(alvo[0], areaL - 2 * folga)
    height: Math.min(alvo[1], areaA - 2 * folga)
    readonly property bool compacta: !pagina && vista !== "painel" && vista !== "confirmar"
    radius: ilha ? (naBarra ? 12 : 26) : Math.min(28, height / 2)
    topLeftRadius: ilha ? 0 : radius
    topRightRadius: topLeftRadius

    component Mola: NumberAnimation {
        duration: card.reduzir ? 90 : 340
        easing.type: card.reduzir ? Easing.OutQuad : Easing.OutBack
        easing.overshoot: 0.7
    }
    // A ilha estica para os lados e logo atrás desce, com mais mola; para fechar, só recolhe.
    component Estica: SequentialAnimation {
        id: estica
        property int espera: 0
        property int tempo: 480
        property real folga: 1.1
        property bool cresce: true
        PauseAnimation { duration: card.ilha && estica.cresce && !card.reduzir ? estica.espera : 0 }
        NumberAnimation {
            duration: card.reduzir ? 90 : !card.ilha ? 340 : estica.cresce ? estica.tempo : 250
            easing.type: card.reduzir ? Easing.OutQuad : card.ilha && !estica.cresce ? Easing.InOutCubic : Easing.OutBack
            easing.overshoot: card.ilha ? estica.folga : 0.7
        }
    }
    Behavior on width { id: largar; enabled: card.pronto; Estica { cresce: largar.targetValue > card.width } }
    Behavior on height { id: descer; enabled: card.pronto; Estica { cresce: descer.targetValue > card.height; espera: 50; tempo: 560; folga: 1.5 } }

    // Ao sair da barra, as ondas acendem e uma luz atravessa o quadro.
    property real clarao: 0
    onNaBarraChanged: if (!naBarra && ilha && !reduzir) acender.restart()
    NumberAnimation { id: acender; target: card; property: "clarao"; from: 1; to: 0; duration: 1100; easing.type: Easing.OutQuad }

    readonly property bool ditando: modelo.ditando
    onDitandoChanged: if (ditando) aberto = comTeclado = false;     // o cursor é o do outro programa

    // ── volume: aparece por um instante, até por cima do painel ──
    property bool mostrandoVolume: false
    property real volumeNaTela: 0
    Connections {
        target: card.modelo
        function onVolumeMudou() {
            if (card.comTeclado)   // está escrevendo: não troca o painel debaixo dos dedos
                return;
            subir.stop();
            if (!card.mostrandoVolume)
                card.volumeNaTela = card.modelo.volume.de;
            subir.to = card.modelo.volume.para;
            subir.start();
            card.mostrandoVolume = true;
            sumirVolume.restart();
        }
    }
    SequentialAnimation {
        id: subir
        property real to: 0
        PauseAnimation { duration: 260 }   // espera a forma abrir, para a barra ser vista andando
        NumberAnimation { target: card; property: "volumeNaTela"; to: subir.to; duration: 550; easing.type: Easing.OutCubic }
    }
    Timer { id: sumirVolume; interval: 2200; onTriggered: card.mostrandoVolume = false }

    // ── relógio ──
    property real agora: Date.now()
    Timer {
        interval: 100
        repeat: true
        triggeredOnStart: true
        running: card.modelo.relogios.count > 0 && (card.vista === "relogio" || card.vista === "painel")
        onTriggered: card.agora = Date.now()
    }
    // Medida à parte: a largura do próprio texto depende da largura do card, e viraria um laço.
    TextMetrics {
        id: medidaNome
        text: nomeRelogio.text
        font: nomeRelogio.font
    }
    // Na pílula cabe um: a contagem regressiva que acaba antes, ou o mais recente.
    readonly property var relogio: {
        let melhor = null;
        for (let i = 0; i < modelo.relogios.count; i++) {
            const r = modelo.relogios.get(i);
            if (!melhor || (r.duracao > 0 && (melhor.duracao === 0 || r.inicio + r.duracao < melhor.inicio + melhor.duracao))
                    || (r.duracao === 0 && melhor.duracao === 0))
                melhor = r;
        }
        return melhor;
    }
    function hora(r) {
        if (!r)
            return "";
        const d = modelo.decorrido(r, agora);
        const s = r.duracao > 0 ? Math.max(0, Math.ceil(r.duracao - d)) : Math.floor(d);
        const dois = n => String(n).padStart(2, "0");
        return (s >= 3600 ? Math.floor(s / 3600) + ":" : "") + dois(Math.floor(s % 3600 / 60)) + ":" + dois(s % 60);
    }

    // ── posição ──
    // Guardada como o centro da pílula em repouso. "embaixo" diz para que lado o card cresce.
    readonly property int folga: 8
    readonly property int encosta: 24
    property bool pronto: false
    property bool arrastando: false
    property real cx: 0
    property real cy: 0
    property bool embaixo: false

    function dentro(v, tamanho, area) { return Math.max(0, Math.min(v, area - tamanho)); }
    x: encaixado ? Math.round((areaL - width) / 2) : dentro(cx - width / 2, width, areaL)
    y: encaixado ? (ilha ? 0 : folga) : dentro(embaixo ? cy + 17 - height : cy - 17, height, areaA)
    Behavior on cx { enabled: card.pronto && !card.arrastando; Mola {} }
    Behavior on cy { enabled: card.pronto && !card.arrastando; Mola {} }

    function posicionar() {
        if (areaL <= 0 || areaA <= 0 || !nomeMonitor)
            return;
        pronto = false;
        const g = guardada;
        embaixo = g ? !!g.embaixo : false;
        cx = Math.max(60 + folga, Math.min(g ? g.cx : areaL / 2, areaL - 60 - folga));
        cy = Math.max(17 + folga, Math.min(g ? g.cy : 57, areaA - 17 - folga));
        Qt.callLater(() => card.pronto = true);
    }
    onAreaLChanged: posicionar()
    onAreaAChanged: posicionar()
    onNomeMonitorChanged: posicionar()
    Component.onCompleted: posicionar()

    // Depois de soltar: encosta na borda se estiver perto e guarda a posição.
    function assentar() {
        let nx = x, ny = y;
        if (nx < encosta) nx = folga;
        else if (nx + width > areaL - encosta) nx = areaL - width - folga;
        if (ny < encosta) ny = folga;
        else if (ny + height > areaA - encosta) ny = areaA - height - folga;
        const baixo = ny + height / 2 > areaA / 2;
        // troca o lado de crescimento sem mover o card
        const atualY = y;
        embaixo = baixo;
        cy = baixo ? atualY + height - 17 : atualY + 17;
        arrastando = false;
        // perto da borda, a pílula em repouso também encosta nela
        cx = nx <= folga ? folga + 60 : nx + width >= areaL - folga ? areaL - folga - 60 : nx + width / 2;
        cy = baixo ? ny + height - 17 : ny + 17;
        solto(cx, cy, baixo);
    }

    // ── teclado ──
    // Só depois de a pessoa clicar no card ou usar o atalho. Um card que abre embaixo do mouse
    // não pode tomar o teclado de quem está digitando em outra janela.
    property bool comTeclado: false
    readonly property bool aceitaTeclado: vista === "painel" || vista === "confirmar" || pagina
    onAceitaTecladoChanged: if (!aceitaTeclado) comTeclado = false
    function pegarTeclado() {
        if (!aceitaTeclado)
            return;
        comTeclado = true;
        if (vista === "painel") {
            aberto = true;   // em uso: não fecha sozinho quando a resposta termina
            campo.forceActiveFocus();
        } else if (pagina) {
            teclas.forceActiveFocus();
        } else {
            confirmar.forceActiveFocus();
        }
    }
    function abrirPagina(qual, parte) {
        mostrandoVolume = false;
        aba = qual;
        aberto = true;
        pegarTeclado();
        if (paginaExtra && paginaExtra.abrirParte)
            paginaExtra.abrirParte(parte || "");
    }

    function escapar() {
        if (paginaExtra && paginaExtra.voltar && paginaExtra.voltar())
            return;
        if (vista === "confirmar")
            modelo.responder(modelo.confirmacao.id, false);
        else
            fechar();
    }
    function fechar() {
        aberto = mostrarPedido = false;
        if (estado === "respondendo")
            modelo.enviar({ t: "fechar" });
    }

    // ── aparência ──
    color: encaixado ? corBarra : "black"
    clip: true

    // Relógio único das animações contínuas, a 30 quadros por segundo de propósito: a superfície
    // tem o tamanho da tela, e na taxa do monitor o card parado gastaria à toa.
    property real tempo: 0
    Timer {
        interval: 33
        repeat: true
        running: card.visible && !card.reduzir
        onTriggered: card.tempo += 0.033
    }

    // Onde ficam a cor e as ondas. Solto, o card inteiro; na ilha, um quadro dentro dela: a moldura e o
    // cabeçalho continuam pretos, como a barra.
    Item {
        id: quadro
        anchors { fill: parent; topMargin: card.cabeca; leftMargin: card.moldura; rightMargin: card.moldura; bottomMargin: card.moldura }
        readonly property real raio: card.ilha ? Math.max(0, Math.min(18, height / 2)) : card.radius
        visible: height > 0
    }

    ShaderEffect {
        anchors.fill: quadro
        visible: quadro.visible
        property real tempo: card.tempo
        property real raio: quadro.raio
        property size tamanho: Qt.size(width, height)
        // mais presente quando ele ouve ou pensa, mais discreto atrás de texto
        property real base: ["ouvindo", "pensando"].indexOf(card.vista) >= 0 ? 0.6 : card.compacta ? 0.45 : 0.2
        property real forca: base + 0.9 * card.clarao
        Behavior on base { NumberAnimation { duration: 400 } }
        fragmentShader: card.fundo === "malha" ? "malha.frag.qsb" : "grade.frag.qsb"
    }

    // A ilha tem um degradê: a cor do Sputnik, a da capa do disco ou a da página aberta.
    Rectangle {
        id: degrade
        property color tom: card.corIlha
        Behavior on tom { ColorAnimation { duration: 400; easing.type: Easing.OutCubic } }
        // Fechando, fica a cor que estava.
        Binding on tom {
            when: !card.naBarra
            value: ({ musica: musica.cor, calendario: card.corCalendario, notificacoes: card.corNotificacoes })[card.vista]
                || (card.qualExtra >= 0 && card.extras[card.qualExtra].cor) || card.corIlha
            restoreMode: Binding.RestoreNone
        }
        anchors.fill: quadro
        radius: quadro.raio
        opacity: card.ilha && !card.naBarra ? 1 : 0
        visible: opacity > 0 && quadro.visible
        Behavior on opacity { NumberAnimation { duration: 250 } }
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Qt.alpha(degrade.tom, 0.85) }
            GradientStop { position: 0.45; color: Qt.alpha(degrade.tom, 0.35) }
            GradientStop { position: 1; color: Qt.alpha(degrade.tom, 0.12) }
        }
    }

    ClippingRectangle {
        anchors.fill: quadro
        radius: quadro.raio
        color: "transparent"
        visible: card.clarao > 0 && quadro.visible
        Rectangle {
            width: 260; height: parent.height * 2
            anchors.verticalCenter: parent.verticalCenter
            rotation: 18
            x: -width - 60 + (parent.width + width + 120) * (1 - card.clarao)
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: "transparent" }
                GradientStop { position: 0.6; color: Qt.rgba(1, 1, 1, 0.22) }
                GradientStop { position: 1; color: "transparent" }
            }
        }
    }

    // ── arrastar e clicar ──
    MouseArea {
        id: pega
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.MiddleButton
        property point inicio
        property point pegada
        cursorShape: card.arrastando ? Qt.ClosedHandCursor : Qt.ArrowCursor

        onPressed: e => {
            inicio = mapToItem(card.parent, e.x, e.y);
            pegada = Qt.point(inicio.x - card.x, inicio.y - card.y);
        }
        onPositionChanged: e => {
            if (!(pressedButtons & Qt.LeftButton) || card.encaixado)
                return;
            const p = mapToItem(card.parent, e.x, e.y);
            if (!card.arrastando) {
                if (Math.hypot(p.x - inicio.x, p.y - inicio.y) < 6)
                    return;
                card.arrastando = true;
            }
            card.cx = card.dentro(p.x - pegada.x, card.width, card.areaL) + card.width / 2;
            const ny = card.dentro(p.y - pegada.y, card.height, card.areaA);
            card.cy = card.embaixo ? ny + card.height - 17 : ny + 17;
        }
        onReleased: e => {
            if (e.button === Qt.MiddleButton) {
                card.modelo.alternarMudo();
                return;
            }
            if (!card.arrastando) {
                card.clicado();
                return;
            }
            const p = mapToItem(card.parent, e.x, e.y);
            if (p.x < 0 || p.y < 0 || p.x >= card.areaL || p.y >= card.areaA)
                card.soltoFora(p.x, p.y);
            else
                card.assentar();
            card.arrastando = false;
        }
        onCanceled: if (card.arrastando) card.assentar()
    }

    function clicado() {
        if (ilha && (vista === "painel" || pagina)) {
            pegarTeclado();     // o clique usa a ilha; ela fecha com Esc ou com um clique fora
            return;
        }
        if (vista === "confirmar")
            pegarTeclado();
        if (vista === "confirmar" || vista === "ouvindo")
            return;
        if (vista === "painel")
            fechar();
        else
            aberto = true;
    }

    // ── cabeçalho da ilha: a data e a hora que ela cobriu, e as abas ──
    Item {
        anchors { left: parent.left; right: parent.right; top: parent.top }
        height: card.cabeca
        visible: card.ilha
        opacity: card.naBarra ? 0 : 1
        Behavior on opacity { NumberAnimation { duration: card.naBarra ? 80 : 220 } }

        SystemClock { id: relogio; enabled: card.visible && card.ilha; precision: SystemClock.Minutes }
        component Canto: Text {
            anchors.verticalCenter: parent.verticalCenter
            color: Qt.rgba(1, 1, 1, 0.7)
            font { family: "monospace"; pixelSize: 11; weight: Font.Bold; letterSpacing: 1 }
        }
        Canto {
            anchors { left: parent.left; leftMargin: 22 }
            text: relogio.date.toLocaleDateString(Qt.locale("pt_BR"), "ddd dd MMM").replace(/\./g, "").toUpperCase()
        }
        Canto {
            anchors { right: parent.right; rightMargin: 22 }
            text: Qt.formatTime(relogio.date, "hh:mm")
        }
        Row {
            anchors.centerIn: parent
            spacing: 4
            visible: card.vista === "painel" || card.pagina
            Repeater {
                model: ["sputnik"].concat(card.paginas).filter(p => p !== "notificacoes" || notificacoes.tem)
                Rectangle {
                    id: botaoAba
                    required property string modelData
                    readonly property bool atual: card.vista === (modelData === "sputnik" ? "painel" : modelData)
                    width: 46; height: 20; radius: 10
                    color: Qt.rgba(1, 1, 1, atual ? 0.18 : dedoAba.containsMouse ? 0.1 : 0)
                    Row {
                        anchors.centerIn: parent
                        visible: botaoAba.modelData === "sputnik"
                        spacing: 4
                        Repeater { model: 2; Rectangle { width: 4; height: 8; radius: 2; opacity: botaoAba.atual ? 1 : 0.6 } }
                    }
                    Text {
                        anchors.centerIn: parent
                        visible: botaoAba.modelData === "musica"
                        text: "♫"
                        color: "white"
                        opacity: botaoAba.atual ? 1 : 0.6
                        font.pixelSize: 14
                    }
                    Text {
                        readonly property var extra: card.extras.find(e => e.nome === botaoAba.modelData)
                        anchors.centerIn: parent
                        visible: !!extra
                        text: extra ? extra.icone || "•" : ""
                        color: "white"
                        opacity: botaoAba.atual ? 1 : 0.6
                        font { family: "monospace"; pixelSize: 15 }
                    }
                    Rectangle {     // uma folhinha
                        anchors.centerIn: parent
                        visible: botaoAba.modelData === "calendario"
                        opacity: botaoAba.atual ? 1 : 0.6
                        width: 12; height: 12; radius: 3
                        color: "transparent"
                        border { color: "white"; width: 1.5 }
                        Rectangle { width: parent.width; height: 4; radius: 2; color: "white" }
                    }
                    Item {          // um sino, com um ponto quando há o que ler
                        anchors.centerIn: parent
                        visible: botaoAba.modelData === "notificacoes"
                        opacity: botaoAba.atual ? 1 : 0.6
                        width: 12; height: 12
                        Rectangle { x: 1.5; width: 9; height: 9; color: "white"; topLeftRadius: 4.5; topRightRadius: 4.5 }
                        Rectangle { y: 8; width: 12; height: 1.5; radius: 0.75; color: "white" }
                        Rectangle { x: 4; y: 10.5; width: 4; height: 1.5; radius: 0.75; color: "white" }
                        Rectangle { x: 8; y: -2; width: 6; height: 6; radius: 3; color: "#ff6961"; visible: notificacoes.quantas > 0 }
                    }
                    MouseArea {
                        id: dedoAba
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: card.abrirPagina(botaoAba.modelData)
                    }
                }
            }
        }
    }

    // ── rosto: só na ilha, ao lado da conversa ──
    Vista {
        id: rosto
        ativa: card.ilha && (card.vista === "painel" || card.vista === "confirmar")
        reduzir: card.reduzir
        Rosto {
            width: card.larguraRosto
            height: parent.height
            modelo: card.modelo
            ativa: rosto.ativa
            entrada: rosto.entrada
            reduzir: card.reduzir
            destaque: card.corViva
            ponteiro: card.ponteiro
            centro: Qt.point(card.x + width / 2, card.cabeca + 62)
        }
    }

    // As teclas das páginas. O painel e a confirmação têm as suas.
    Item {
        id: teclas
        Keys.onPressed: e => {
            const mes = { [Qt.Key_Left]: -1, [Qt.Key_Right]: 1 }[e.key];
            if (e.key === Qt.Key_Escape)
                card.escapar();
            else if (card.paginaExtra)
                return void (e.accepted = !!card.paginaExtra.tecla && !!card.paginaExtra.tecla(e));
            else if (card.vista === "calendario" && mes)
                calendario.salto += mes;
            else if (card.vista === "musica" && e.key === Qt.Key_Space && musica.tocador)
                musica.tocador.togglePlaying();
            else
                return;
            e.accepted = true;
        }
    }

    // ── música ──
    Vista {
        id: vistaMusica
        ativa: card.vista === "musica"
        reduzir: card.reduzir
        anchors.fill: undefined
        y: card.cabeca
        width: card.larguraIlha
        height: 168
        Musica {
            id: musica
            anchors.fill: parent
            ativa: vistaMusica.ativa
            entrada: vistaMusica.entrada
            comando: card.comandoMusica
        }
    }

    // ── calendário ──
    Vista {
        id: vistaCalendario
        ativa: card.vista === "calendario"
        reduzir: card.reduzir
        anchors.fill: undefined
        y: card.cabeca
        width: card.larguraIlha
        height: 220
        Calendario {
            id: calendario
            anchors.fill: parent
            ativa: vistaCalendario.ativa
            entrada: vistaCalendario.entrada
            hoje: relogio.date
            cor: card.corCalendario
        }
    }

    // ── notificações ──
    Vista {
        id: vistaNotificacoes
        ativa: card.vista === "notificacoes"
        reduzir: card.reduzir
        anchors.fill: undefined
        y: card.cabeca
        width: card.larguraIlha
        height: notificacoes.alturaIdeal
        Notificacoes {
            id: notificacoes
            anchors.fill: parent
            ligado: card.encaixado
            ativa: vistaNotificacoes.ativa
            entrada: vistaNotificacoes.entrada
            cor: card.corNotificacoes
        }
    }

    // ── páginas da própria pessoa ──
    Repeater {
        id: vistasExtras
        model: card.extras
        Vista {
            id: vistaDela
            required property var modelData
            property alias item: paginaDela.item
            readonly property real altura: paginaDela.item ? paginaDela.item.alturaIdeal || 200 : 100
            readonly property real largura: Math.max(card.larguraIlha, paginaDela.item ? paginaDela.item.larguraIdeal || 0 : 0)
            ativa: card.vista === modelData.nome
            reduzir: card.reduzir
            anchors.fill: undefined
            y: card.cabeca
            width: largura
            height: altura
            Loader {
                id: paginaDela
                anchors.fill: parent
                source: "file://" + vistaDela.modelData.arquivo
                onLoaded: {
                    item.card = card;
                    item.ativa = Qt.binding(() => vistaDela.ativa);
                    item.entrada = Qt.binding(() => vistaDela.entrada);
                }
            }
            Text {
                anchors.centerIn: parent
                visible: paginaDela.status === Loader.Error
                text: "Esta página tem um erro. Veja o registro do card."
                color: "white"
                font { family: card.fonte; pixelSize: 13 }
            }
        }
    }

    // ── repouso ──
    Vista {
        ativa: card.vista === "repouso"
        reduzir: card.reduzir
        Olhos {
            anchors.centerIn: parent
            alvo: card.ponteiro
            centro: Qt.point(card.x + card.width / 2, card.y + card.height / 2)
            acordado: card.modelo.ligado
            cor: card.modelo.janela ? card.corOuvindo : "white"
            reduzir: card.reduzir
        }
    }

    // ── mudo ──
    Vista {
        ativa: card.vista === "mudo"
        reduzir: card.reduzir
        Microfone { anchors.centerIn: parent; cortado: true; cor: card.apagado }
    }

    // ── volume ──
    Vista {
        ativa: card.vista === "volume"
        reduzir: card.reduzir
        readonly property bool semSom: !!card.modelo.volume && card.modelo.volume.mudo
        AltoFalante {
            id: iconeVolume
            anchors { left: parent.left; leftMargin: 20; verticalCenter: parent.verticalCenter }
            nivel: card.volumeNaTela / 100
            mudo: parent.semSom
        }
        Rectangle {
            anchors { left: iconeVolume.right; leftMargin: 14; right: textoVolume.left; rightMargin: 12; verticalCenter: parent.verticalCenter }
            height: 7; radius: 3.5
            color: Qt.rgba(1, 1, 1, 0.16)
            Rectangle {
                width: Math.max(height, parent.width * card.volumeNaTela / 100)
                height: parent.height; radius: parent.radius
                color: parent.parent.semSom ? card.apagado : "white"
            }
        }
        Text {
            id: textoVolume
            anchors { right: parent.right; rightMargin: 20; verticalCenter: parent.verticalCenter }
            width: 42
            horizontalAlignment: Text.AlignRight
            text: parent.semSom ? "mudo" : Math.round(card.volumeNaTela) + "%"
            color: "white"
            font { family: card.fonte; pixelSize: 14; weight: Font.DemiBold; features: { "tnum": 1 } }
        }
    }

    // ── relógio ──
    Vista {
        ativa: card.vista === "relogio"
        reduzir: card.reduzir
        Relogio {
            id: mostrador
            anchors { left: parent.left; leftMargin: 14; verticalCenter: parent.verticalCenter }
            width: 22; height: 22
            cor: card.corRelogio
            decorrido: card.relogio ? card.modelo.decorrido(card.relogio, card.agora) : 0
            duracao: card.relogio ? card.relogio.duracao : 0
            pausado: !!card.relogio && card.relogio.situacao === "pausado"
        }
        Text {
            id: nomeRelogio
            anchors { left: mostrador.right; leftMargin: 12; right: horaRelogio.left; rightMargin: 12; verticalCenter: parent.verticalCenter }
            text: card.relogio ? card.relogio.nome + (card.modelo.relogios.count > 1 ? "  +" + (card.modelo.relogios.count - 1) : "") : ""
            textFormat: Text.PlainText
            elide: Text.ElideRight
            color: "white"
            font { family: card.fonte; pixelSize: 14; weight: Font.DemiBold }
        }
        Text {
            id: horaRelogio
            anchors { right: parent.right; rightMargin: 18; verticalCenter: parent.verticalCenter }
            text: card.hora(card.relogio)
            color: card.corRelogio
            opacity: mostrador.pausado ? 0.5 : 1
            font { family: card.fonte; pixelSize: 15; weight: Font.Bold; features: { "tnum": 1 } }
        }
    }

    // ── percebeu voz: onda discreta ──
    Vista {
        ativa: card.vista === "percebeu"
        reduzir: card.reduzir
        Onda {
            anchors.centerIn: parent
            height: 18
            faixas: 8
            cor: card.apagado
            alvo: card.modelo.bandas
            ativa: card.vista === "percebeu" && card.modelo.voz
        }
    }

    // ── ouvindo ──
    Vista {
        ativa: card.vista === "ouvindo"
        reduzir: card.reduzir
        Onda {
            anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 10 }
            height: 36
            cor: card.corOuvindo
            alvo: card.modelo.bandas
            ativa: card.vista === "ouvindo" && card.modelo.voz
            opacity: card.transcrevendo ? 0 : 1
            Behavior on opacity { NumberAnimation { duration: 150 } }
        }
        Carregando {
            cor: card.corOuvindo
            anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: 16 }
            opacity: card.transcrevendo ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: 150 } }
        }
        Text {
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 20 }
            anchors.bottomMargin: card.modelo.ditando ? 34 : 10
            text: card.modelo.parcial
            textFormat: Text.PlainText
            elide: Text.ElideLeft
            horizontalAlignment: Text.AlignHCenter
            color: "white"
            font { family: card.fonte; pixelSize: 13 }
        }
    }

    // ── ditado: o que mostrar embaixo da onda ──
    Vista {
        ativa: card.vista === "ouvindo" && card.modelo.ditando
        reduzir: card.reduzir
        Text {
            anchors { left: parent.left; leftMargin: 20; right: pararDitado.left; rightMargin: 10; verticalCenter: pararDitado.verticalCenter }
            text: "Ditando. Diga \"para de escrever\""
            elide: Text.ElideRight
            color: card.apagado
            font { family: card.fonte; pixelSize: 12 }
        }
        Botao {
            id: pararDitado
            anchors { right: parent.right; rightMargin: 12; bottom: parent.bottom; bottomMargin: 7 }
            implicitHeight: 24
            texto: "Parar"
            onClicado: card.modelo.enviar({ t: "ditado", ligado: false })
        }
    }

    // ── pensando ──
    Vista {
        ativa: card.vista === "pensando"
        reduzir: card.reduzir
        Carregando { anchors.centerIn: parent }
        PararNaPilula {}
    }

    component PararNaPilula: Parar {
        anchors { right: parent.right; rightMargin: 7; verticalCenter: parent.verticalCenter }
        visible: card.modelo.ocupado
        onClicado: card.modelo.parar()
    }

    component Carregando: Bolinha {
        width: 24; height: 24
        giro: card.tempo * 260 % 360
        cor: card.corViva
        enabled: false      // só enfeite: o clique é do card
    }

    component Bolinhas: Row {
        id: fila
        property real tamanho: 18
        signal escolhida(string tid)
        spacing: 8
        Repeater {
            model: card.modelo.tarefas
            Bolinha {
                required property var model
                width: fila.tamanho; height: fila.tamanho
                situacao: model.situacao
                progresso: model.progresso
                giro: card.tempo * 260 % 360
                cor: card.corViva
                onClicada: fila.escolhida(model.tid)
            }
        }
    }

    // ── trabalhando ──
    Vista {
        ativa: card.vista === "trabalhando"
        reduzir: card.reduzir
        Bolinhas {
            anchors.centerIn: parent
            onEscolhida: tid => { painel.tarefaAberta = tid; card.aberto = true; }
        }
        PararNaPilula {}
    }

    // ── erro ──
    Vista {
        ativa: card.vista === "erro"
        reduzir: card.reduzir
        Rectangle {
            id: pontoErro
            anchors { left: parent.left; leftMargin: 22; verticalCenter: parent.verticalCenter }
            width: 8; height: 8; radius: 4
            color: card.ilha ? card.corViva : card.perigo
        }
        Text {
            anchors { left: pontoErro.right; leftMargin: 12; right: botaoErro.visible ? botaoErro.left : parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
            text: card.modelo.erroTexto
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
            color: "white"
            font { family: card.fonte; pixelSize: 13 }
        }
        Botao {
            id: botaoErro
            anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter }
            visible: card.modelo.erroAcao !== ""
            texto: card.modelo.erroAcao
            onClicado: card.modelo.enviar({ t: "acao_erro" })
        }
    }

    // ── painel: resposta, tarefas e campo de texto ──
    Vista {
        id: painel
        property string tarefaAberta: ""
        readonly property real alturaIdeal: 20 + topo.height + corpo.anchors.topMargin + corpo.contentHeight
            + (corpo.contentHeight > 0 ? 14 : 0) + caixa.height + 16
        ativa: card.vista === "painel"
        reduzir: card.reduzir
        // Largura fixa: o texto não pode se reorganizar enquanto a forma cresce.
        anchors.fill: undefined
        x: card.ilha ? card.larguraRosto : 0
        y: card.cabeca
        width: 420
        height: card.height - card.cabeca - card.moldura

        Item {
            id: topo
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 16; topMargin: 14 }
            height: 26
            Bolinhas {
                anchors { left: parent.left; verticalCenter: parent.verticalCenter }
                onEscolhida: tid => painel.tarefaAberta = painel.tarefaAberta === tid ? "" : tid
            }
            // Voz do assistente: outra cor e outra forma, para não confundir com a da pessoa.
            Row {
                anchors { left: parent.left; leftMargin: card.modelo.tarefas.count * 26; verticalCenter: parent.verticalCenter }
                spacing: 4
                visible: card.modelo.falando
                Repeater {
                    model: 5
                    Rectangle {
                        required property int index
                        anchors.verticalCenter: parent.verticalCenter
                        width: 6; height: 6; radius: 3
                        color: "#a06bff"
                        scale: card.reduzir ? 1 : 0.7 + 0.5 * Math.max(0, Math.sin(card.tempo * 7 - index * 0.9))
                    }
                }
            }
            Row {
                anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                spacing: 8
                Botao {
                    visible: card.variosMonitores && !card.encaixado
                    implicitHeight: 26
                    texto: "Outro monitor"
                    onClicado: card.outroMonitor()
                }
                Botao {
                    visible: card.modelo.ocupado
                    implicitHeight: 26
                    texto: "■  Parar"
                    fundo: Qt.alpha(card.perigo, 0.45)
                    onClicado: card.modelo.parar()
                }
                Rectangle {
                    visible: card.modelo.ligado
                    width: 26; height: 26; radius: 13
                    color: card.modelo.mudo ? Qt.alpha(card.perigo, 0.3) : Qt.rgba(1, 1, 1, 0.12)
                    Microfone { anchors.centerIn: parent; cortado: card.modelo.mudo }
                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: card.modelo.alternarMudo() }
                }
                Rectangle {
                    visible: card.modelo.ligado
                    width: 26; height: 26; radius: 13
                    color: areaDesligar.containsMouse ? Qt.alpha(card.perigo, 0.45) : Qt.rgba(1, 1, 1, 0.12)
                    opacity: card.modelo.trocando === "desligando" ? 0.4 : 1
                    Energia { anchors.centerIn: parent; width: 14; height: 14 }
                    MouseArea { id: areaDesligar; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: card.modelo.alternarEnergia() }
                }
            }
        }

        Flickable {
            id: corpo
            anchors { left: parent.left; right: parent.right; top: topo.bottom; bottom: caixa.top; margins: 20; topMargin: 12; bottomMargin: 14 }
            contentHeight: coluna.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            property bool noFim: true
            onMovementEnded: noFim = atYEnd
            onContentHeightChanged: if (noFim && contentHeight > height) contentY = contentHeight - height
            onHeightChanged: if (noFim) contentY = Math.max(0, contentHeight - height)
            ScrollBar.vertical: ScrollBar { policy: corpo.contentHeight > corpo.height + 1 ? ScrollBar.AsNeeded : ScrollBar.AlwaysOff }

            Column {
                id: coluna
                width: corpo.width
                spacing: 12

                Repeater {
                    model: card.modelo.relogios
                    Item {
                        id: contagem
                        required property var model
                        readonly property bool pausado: model.situacao === "pausado"
                        width: coluna.width
                        height: 34
                        Relogio {
                            id: mostradorLinha
                            anchors.verticalCenter: parent.verticalCenter
                            cor: card.corRelogio
                            decorrido: card.modelo.decorrido(contagem.model, card.agora)
                            duracao: contagem.model.duracao
                            pausado: contagem.pausado
                        }
                        Text {
                            anchors { left: mostradorLinha.right; leftMargin: 10; right: botoesContagem.left; rightMargin: 10; verticalCenter: parent.verticalCenter }
                            text: card.hora(contagem.model) + "  " + contagem.model.nome
                            textFormat: Text.PlainText
                            elide: Text.ElideRight
                            color: "white"
                            font { family: card.fonte; pixelSize: 14; weight: Font.DemiBold; features: { "tnum": 1 } }
                        }
                        Row {
                            id: botoesContagem
                            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                            spacing: 6
                            Botao {
                                implicitHeight: 28
                                texto: contagem.pausado ? "Continuar" : "Pausar"
                                onClicado: card.modelo.enviar({ t: "relogio", id: contagem.model.rid, acao: contagem.pausado ? "continuar" : "pausar" })
                            }
                            Botao {
                                implicitHeight: 28
                                texto: "Parar"
                                onClicado: card.modelo.enviar({ t: "relogio", id: contagem.model.rid, acao: "parar" })
                            }
                        }
                    }
                }

                Repeater {
                    model: card.modelo.tarefas
                    Item {
                        id: linha
                        required property var model
                        visible: model.tid === painel.tarefaAberta
                        width: coluna.width
                        height: 40
                        Column {
                            anchors { left: parent.left; right: cancelar.left; rightMargin: 10; verticalCenter: parent.verticalCenter }
                            Text {
                                width: parent.width; elide: Text.ElideRight; textFormat: Text.PlainText
                                text: linha.model.titulo; color: "white"
                                font { family: card.fonte; pixelSize: 14; weight: Font.DemiBold }
                            }
                            Text {
                                width: parent.width; elide: Text.ElideRight; textFormat: Text.PlainText
                                text: linha.model.passo; color: card.apagado
                                font { family: card.fonte; pixelSize: 12 }
                            }
                        }
                        Botao {
                            id: cancelar
                            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                            visible: linha.model.situacao === "rodando"
                            texto: "Cancelar"
                            onClicado: card.modelo.enviar({ t: "cancelar", id: linha.model.tid })
                        }
                    }
                }

                // O que a pessoa pediu, à direita, como numa conversa.
                Item {
                    visible: card.modelo.pedido !== ""
                    width: coluna.width
                    height: balao.height
                    Rectangle {
                        id: balao
                        anchors.right: parent.right
                        width: textoPedido.width + 26
                        height: textoPedido.height + 16
                        radius: 16
                        color: Qt.rgba(1, 1, 1, 0.13)
                        Text {
                            id: textoPedido
                            x: 13; y: 8
                            width: Math.min(implicitWidth, coluna.width - 70)
                            text: card.modelo.pedido
                            textFormat: Text.PlainText
                            wrapMode: Text.Wrap
                            maximumLineCount: 6
                            elide: Text.ElideRight
                            color: "white"
                            font { family: card.fonte; pixelSize: 14 }
                        }
                    }
                }

                Row {
                    id: carregando
                    property bool demorou: false
                    visible: card.modelo.esperando && ["pensando", "trabalhando"].indexOf(card.estado) >= 0
                    onVisibleChanged: demorou = false
                    height: card.modelo.pedidoPorVoz ? 26 : 20
                    spacing: 5
                    Carregando { visible: card.modelo.pedidoPorVoz; anchors.verticalCenter: parent.verticalCenter }
                    Timer { interval: 8000; running: carregando.visible; onTriggered: carregando.demorou = true }
                    Repeater {
                        model: card.modelo.pedidoPorVoz ? 0 : 3
                        Rectangle {
                            required property int index
                            anchors.verticalCenter: parent.verticalCenter
                            width: 7; height: 7; radius: 3.5
                            color: "#a06bff"
                            opacity: card.reduzir ? 0.8 : 0.35 + 0.65 * Math.max(0, Math.sin(card.tempo * 6 - index * 0.9))
                        }
                    }
                    Text {
                        visible: carregando.demorou
                        leftPadding: 6
                        anchors.verticalCenter: parent.verticalCenter
                        text: "Ainda trabalhando nisso…"
                        color: card.apagado
                        font { family: card.fonte; pixelSize: 13 }
                    }
                }

                Text {
                    width: parent.width
                    visible: text !== ""
                    text: card.modelo.resposta
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: "white"
                    lineHeight: 1.25
                    font { family: card.fonte; pixelSize: 15 }
                }

                Repeater {
                    model: card.modelo.fontes
                    Text {
                        id: fonteItem
                        required property var modelData
                        width: coluna.width
                        elide: Text.ElideRight
                        textFormat: Text.PlainText
                        text: "↗ " + (modelData.titulo || modelData.url)
                        color: card.corViva
                        font { family: card.fonte; pixelSize: 12; underline: areaFonte.containsMouse }
                        MouseArea {
                            id: areaFonte
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: if (/^https?:\/\//.test(fonteItem.modelData.url)) Qt.openUrlExternally(fonteItem.modelData.url)
                        }
                    }
                }
            }
        }

        Rectangle {
            id: caixa
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 14 }
            height: 38
            radius: 19
            color: Qt.rgba(1, 1, 1, 0.09)
            border { width: 1; color: campo.activeFocus ? Qt.alpha(card.corViva, 0.6) : "transparent" }
            TextInput {
                id: campo
                anchors { fill: parent; leftMargin: 16; rightMargin: 42 }
                verticalAlignment: TextInput.AlignVCenter
                clip: true
                color: "white"
                selectionColor: card.destaque
                selectByMouse: true
                font { family: card.fonte; pixelSize: 14 }
                onAccepted: mandar()
                function mandar() {
                    const t = text.trim();
                    if (!t || !card.modelo.ligado)
                        return;
                    card.modelo.enviar({ t: "pedido", texto: t });
                    text = "";
                }
                Keys.onEscapePressed: card.escapar()
            }
            MouseArea {
                anchors.fill: parent
                enabled: !card.comTeclado
                cursorShape: Qt.IBeamCursor
                onClicked: card.pegarTeclado()
            }
            Text {
                anchors { left: parent.left; leftMargin: 16; verticalCenter: parent.verticalCenter }
                visible: campo.text === ""
                text: card.modelo.trocando === "desligando" ? "Desligando…" : card.modelo.trocando === "ligando" ? "Ligando…"
                    : !card.modelo.ligado ? (card.modelo.trocando === "falhou" ? "Não ligou. Veja: sputnik logs" : "O Sputnik está desligado")
                    : card.estado === "ouvindo" ? card.modelo.parcial || "Ouvindo…" : card.modelo.janela ? "Pode falar, estou ouvindo" : "Pergunte ou peça algo"
                color: card.modelo.janela ? card.corOuvindo : card.apagado
                font { family: card.fonte; pixelSize: 14 }
            }
            Botao {
                anchors { right: parent.right; rightMargin: 5; verticalCenter: parent.verticalCenter }
                visible: !card.modelo.ligado
                enabled: card.modelo.trocando !== "ligando" && card.modelo.trocando !== "desligando"
                implicitHeight: 28
                texto: "Ligar"
                fundo: "#7447d6"
                onClicado: card.modelo.alternarEnergia()
            }
            // Vazio: falar. Com texto: enviar.
            Rectangle {
                anchors { right: parent.right; rightMargin: 5; verticalCenter: parent.verticalCenter }
                width: 28; height: 28; radius: 14
                visible: card.modelo.ligado
                color: areaFalar.containsMouse ? "#8d5cf0" : "#7447d6"
                Row {
                    anchors.centerIn: parent
                    visible: campo.text === ""
                    spacing: 2.5
                    Repeater {
                        model: [6, 13, 9, 5]
                        Rectangle {
                            required property int modelData
                            anchors.verticalCenter: parent.verticalCenter
                            width: 2; height: modelData; radius: 1
                        }
                    }
                }
                Text {
                    anchors.centerIn: parent
                    visible: campo.text !== ""
                    text: "↑"
                    color: "white"
                    font { family: card.fonte; pixelSize: 16; weight: Font.Bold }
                }
                MouseArea {
                    id: areaFalar
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: campo.text === "" ? card.modelo.enviar({ t: "ouvir" }) : campo.mandar()
                }
            }
        }
    }

    // ── confirmação ──
    Vista {
        id: confirmar
        // Guarda o conteúdo para a animação de saída não mostrar um card vazio.
        property var c: null
        property bool armado: false
        property int resta: 0
        readonly property var pendente: card.modelo.confirmacao
        readonly property real alturaIdeal: 22 + titulo.height + 12 + Math.min(260, comando.height + 24) + 16 + 32 + 18
        onPendenteChanged: {
            armado = false;
            if (!pendente)
                return;
            c = pendente;
            resta = pendente.expira_s || 60;
        }
        onAtivaChanged: {
            armado = false;
            if (ativa) {
                armar.restart();
                confirmar.forceActiveFocus();
            }
        }
        ativa: card.vista === "confirmar"
        reduzir: card.reduzir
        anchors.fill: undefined
        x: card.ilha ? card.larguraRosto : 0
        y: card.cabeca
        width: 420
        height: card.height - card.cabeca - card.moldura
        focus: ativa
        Keys.onEscapePressed: card.escapar()

        // Um clique que já estava a caminho não confirma nada.
        Timer { id: armar; interval: 500; onTriggered: confirmar.armado = true }
        Connections {
            target: card.modelo
            function onConfirmacaoChanged() { if (confirmar.ativa && card.modelo.confirmacao) armar.restart(); }
        }
        Timer {
            interval: 1000; repeat: true
            running: confirmar.pendente !== null
            onTriggered: {
                confirmar.resta -= 1;
                if (confirmar.resta <= 0)
                    card.modelo.responder(confirmar.pendente.id, false);
            }
        }

        Text {
            id: titulo
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 22 }
            text: confirmar.c ? confirmar.c.resumo : ""
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            maximumLineCount: 3
            elide: Text.ElideRight
            color: "white"
            font { family: card.fonte; pixelSize: 16; weight: Font.DemiBold }
        }
        Rectangle {
            id: molduraComando
            anchors { left: parent.left; right: parent.right; top: titulo.bottom; bottom: rodape.top; margins: 18; topMargin: 12; bottomMargin: 16 }
            radius: 12
            color: Qt.rgba(1, 1, 1, 0.08)
            Flickable {
                id: rolagem
                anchors { fill: parent; margins: 12 }
                contentHeight: comando.height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar { policy: rolagem.contentHeight > rolagem.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff }
                Text {
                    id: comando
                    width: 360
                    text: confirmar.c ? card.modelo.visivel(confirmar.c.detalhe) : ""
                    textFormat: Text.PlainText
                    wrapMode: Text.WrapAnywhere
                    color: "white"
                    font { family: "monospace"; pixelSize: 13 }
                }
            }
        }
        Item {
            id: rodape
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 18 }
            height: 32
            Text {
                anchors { left: parent.left; leftMargin: 4; verticalCenter: parent.verticalCenter }
                readonly property bool root: !!confirmar.c && confirmar.c.risco === "root"
                text: (root ? "Como root · " : "") + confirmar.resta + " s"
                color: root ? card.perigo : card.apagado
                font { family: card.fonte; pixelSize: 12 }
            }
            Row {
                anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                spacing: 8
                Botao {
                    texto: "Cancelar"
                    onClicado: if (confirmar.pendente) card.modelo.responder(confirmar.pendente.id, false)
                }
                Botao {
                    texto: "Confirmar"
                    enabled: confirmar.armado
                    fundo: confirmar.c && confirmar.c.risco === "root" ? card.perigo : card.destaque
                    corTexto: confirmar.c && confirmar.c.risco === "root" ? "white" : "black"
                    onClicado: if (confirmar.pendente) card.modelo.responder(confirmar.pendente.id, true)
                }
            }
        }
    }

    // Em estados expandidos as tarefas continuam à vista, menores.
    Bolinhas {
        x: parent.width - width - 18
        y: card.vista === "erro" ? parent.height - card.moldura - height - 5 : card.cabeca + 8
        tamanho: 12
        spacing: 4
        visible: ["ouvindo", "erro", "confirmar"].indexOf(card.vista) >= 0
        onEscolhida: tid => { painel.tarefaAberta = tid; }
    }

    // O microfone cortado fica à vista em qualquer estado compacto.
    Microfone {
        anchors { left: parent.left; leftMargin: 12; verticalCenter: parent.verticalCenter }
        width: 14; height: 14
        visible: card.modelo.mudo && ["trabalhando", "pensando"].indexOf(card.vista) >= 0
        cortado: true
        cor: card.apagado
    }
}
