// Tudo o que o card sabe. Muda só por mensagens do cérebro (docs/03-arquitetura.md).
import QtQuick
import Quickshell

Scope {
    id: m

    property string estado: "repouso"
    property bool mudo: false
    property bool ditando: false        // o que a pessoa fala está sendo escrito no programa em uso
    property bool telaCheia: false
    property bool debug: false          // mostra embaixo, em tela cheia, o que está acontecendo
    property alias passos: listaPassos  // as últimas linhas do debug: {hora, texto}
    property string telaCheiaEm: ""     // monitor; vazio: o do card
    property bool janela: false         // dá para falar sem chamar
    property var bandas: []
    property bool voz: false
    property string parcial: ""
    property string pedido: ""          // o que a pessoa pediu por último
    property bool pedidoPorVoz: false
    property bool esperando: false      // pediu e ainda não veio nada
    property string respostaId: ""
    property string resposta: ""
    property var fontes: []
    property bool respostaPronta: true
    property var confirmacao: null
    property string erroTexto: ""
    property string erroAcao: ""
    property alias tarefas: listaTarefas
    property alias relogios: listaRelogios
    property var volume: null           // último ajuste: {de, para, mudo}
    signal volumeMudou()
    property bool falando: false        // o assistente está falando
    property bool ligado: true          // há cérebro do outro lado
    property string trocando: ""        // "ligando", "desligando" ou, se não deu certo, "falhou"
    property int rodando: 0             // tarefas em andamento
    // Há algo que o botão de parar interrompe.
    readonly property bool ocupado: ligado && (estado === "pensando" || rodando > 0 || falando || !respostaPronta)

    readonly property var estados: ["repouso", "percebeu", "ouvindo", "pensando", "trabalhando",
        "respondendo", "confirmar", "erro"]

    signal enviar(var msg)
    signal energia(bool ligar)          // quem liga e desliga os serviços é o shell.qml

    ListModel { id: listaTarefas }
    ListModel { id: listaRelogios }
    ListModel { id: listaPassos }

    function receberTexto(linha) {
        let msg;
        try {
            msg = JSON.parse(linha);
        } catch (e) {
            console.warn("mensagem ilegível ignorada");
            return;
        }
        if (msg && typeof msg === "object")
            receber(msg);
    }

    function receber(msg) {
        switch (msg.t) {
        case "ola":   // o cérebro vai mandar tudo de novo: esquece o que havia
            listaTarefas.clear();
            rodando = 0;
            listaRelogios.clear();
            esperando = false;
            pedido = respostaId = resposta = parcial = erroTexto = erroAcao = "";
            fontes = [];
            bandas = [];
            respostaPronta = true;
            confirmacao = null;
            break;
        case "fala":
            falando = !!msg.ligado;
            break;
        case "ditado":
            ditando = !!msg.ligado;
            parcial = "";
            break;
        case "tela_cheia":
            telaCheiaEm = String(msg.tela || "");
            debug = !!msg.debug;
            telaCheia = !!msg.ligado;
            if (!telaCheia || !debug)
                listaPassos.clear();
            break;
        case "debug":
            listaPassos.append({ hora: Qt.formatTime(new Date(), "hh:mm:ss"), texto: String(msg.texto || "") });
            if (listaPassos.count > 6)
                listaPassos.remove(0);
            break;
        case "volume":
            volume = { de: limitar(msg.de), para: limitar(msg.para), mudo: !!msg.mudo };
            volumeMudou();
            break;
        case "relogio":
            atualizarRelogio(msg);
            break;
        case "feito":   // recibo para o terminal
            break;
        case "estado":
            if (estados.indexOf(msg.estado) < 0) {
                console.warn("estado desconhecido:", msg.estado);
                break;
            }
            if (msg.estado === "ouvindo" && estado !== "ouvindo")
                parcial = "";
            estado = msg.estado;
            mudo = !!msg.mudo;
            janela = !!msg.janela;
            break;
        case "onda":
            bandas = msg.b || [];
            voz = !!msg.voz;
            break;
        case "parcial":
            parcial = String(msg.texto || "");
            break;
        case "pedido":
            pedido = String(msg.texto || "");
            pedidoPorVoz = !!msg.voz;
            esperando = true;
            if (respostaPronta) {
                resposta = "";
                fontes = [];
            }
            break;
        case "texto":
            if (msg.id !== respostaId) {
                if (!esperando)
                    pedido = "";        // aviso que não responde a um pedido: tarefa pronta, fim da contagem
                esperando = false;
                respostaId = msg.id;
                resposta = "";
                fontes = [];
            }
            respostaPronta = false;
            resposta += String(msg.acrescenta || "");
            break;
        case "texto_fim":
            if (msg.id === respostaId) {
                fontes = msg.fontes || [];
                respostaPronta = true;
            }
            break;
        case "tarefa":
            atualizarTarefa(msg);
            contarTarefas();
            break;
        case "confirmar":
            confirmacao = msg;
            break;
        case "confirmar_fim":
            if (confirmacao && confirmacao.id === msg.id)
                confirmacao = null;
            break;
        case "erro":
            erroTexto = String(msg.texto || "");
            erroAcao = String(msg.acao || "");
            break;
        default:
            console.warn("mensagem desconhecida:", msg.t);
        }
    }

    function limitar(v) { return Math.max(0, Math.min(100, Number(v) || 0)); }

    // O cérebro manda a hora de início; quem conta na tela é o card.
    function decorrido(r, agora) {
        return r.situacao === "rodando" ? Math.max(0, agora / 1000 - r.inicio) : r.decorrido;
    }

    function atualizarRelogio(msg) {
        const dados = {
            rid: String(msg.id), nome: String(msg.nome || "Timer"), situacao: String(msg.situacao),
            inicio: Number(msg.inicio) || 0, duracao: Number(msg.duracao) || 0, decorrido: Number(msg.decorrido) || 0
        };
        const vivo = dados.situacao === "rodando" || dados.situacao === "pausado";
        for (let i = 0; i < listaRelogios.count; i++) {
            if (listaRelogios.get(i).rid !== dados.rid)
                continue;
            if (vivo)
                listaRelogios.set(i, dados);
            else
                listaRelogios.remove(i);
            return;
        }
        if (vivo)
            listaRelogios.append(dados);
    }

    function atualizarTarefa(msg) {
        const dados = {
            tid: String(msg.id), titulo: String(msg.titulo || ""), situacao: String(msg.situacao || "rodando"),
            passo: String(msg.passo || ""), progresso: typeof msg.progresso === "number" ? msg.progresso : -1
        };
        for (let i = 0; i < listaTarefas.count; i++) {
            if (listaTarefas.get(i).tid !== dados.tid)
                continue;
            if (dados.situacao === "removida")
                listaTarefas.remove(i);
            else
                listaTarefas.set(i, dados);
            return;
        }
        if (dados.situacao !== "removida")
            listaTarefas.append(dados);
    }

    function contarTarefas() {
        let n = 0;
        for (let i = 0; i < listaTarefas.count; i++)
            if (listaTarefas.get(i).situacao === "rodando")
                n++;
        rodando = n;
    }

    function alternarEnergia() {
        if (trocando === "ligando" || trocando === "desligando")
            return;
        trocando = ligado ? "desligando" : "ligando";
        energia(trocando === "ligando");
    }

    function parar() { enviar({ t: "parar" }); }

    function alternarMudo() { enviar({ t: "mudo", ligado: !mudo }); }

    function responder(id, ok) {
        if (!confirmacao || confirmacao.id !== id)
            return;
        confirmacao = null;   // vale uma única vez
        enviar({ t: "resposta", id: id, ok: ok });
    }

    // Comandos vindos do modelo não podem esconder nada: controles, espaços especiais e marcas
    // de direção aparecem escritos.
    function visivel(s) {
        return String(s).replace(/[\u0000-\u0009\u000b-\u001f\u007f-\u00a0\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2000-\u200f\u2028-\u202f\u205f-\u206f\u3000\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff0-\ufffb]|\udb40[\udc00-\udfff]/g,
            c => "⟨U+" + c.codePointAt(0).toString(16).toUpperCase().padStart(4, "0") + "⟩").replace(/\n/g, "⏎\n");
    }
}
