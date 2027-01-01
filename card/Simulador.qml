// Cérebro de mentira, para testar o card sozinho. Só existe com SPUTNIK_TESTE=1.
import QtQuick
import Quickshell
import Quickshell.Io

Scope {
    id: s
    required property var modelo
    property bool onda: false
    signal olhar(int x, int y)
    property real t: 0
    property int passo: -1
    property var contagem: null

    readonly property string textoLongo: "Hoje o dólar comercial está em torno de R$ 5,40, segundo as fontes abaixo. Este é um texto de teste, escrito aos poucos para conferir o streaming, a quebra de linha e o crescimento do card sem cortes nem saltos."

    function mandar(o) { modelo.receberTexto(JSON.stringify(o)); }

    function ir(estado) {
        resposta.stop();
        onda = estado === "percebeu" || estado === "ouvindo";
        if (!onda)
            mandar({ t: "onda", b: [], voz: false });
        if (estado === "erro")
            mandar({ t: "erro", texto: "Sem conexão com o Ollama", acao: "Tentar de novo" });
        if (estado === "confirmar")
            mandar({ t: "confirmar", id: "c" + Date.now(), risco: "root", resumo: "Instalar o htop",
                detalhe: "pacman -S --needed htop", expira_s: 60 });
        if (estado === "trabalhando")
            tarefas(3);
        if (estado === "respondendo") {
            resposta.id = "r" + Date.now();
            resposta.i = 0;
            resposta.start();
        }
        mandar({ t: "estado", estado: estado, mudo: modelo.mudo });
    }

    function tarefas(n) {
        const nomes = ["Procurar notebooks", "Baixar relatório", "Ler 3 páginas", "Buscar arquivos"];
        for (let i = 0; i < 4; i++)
            mandar({ t: "tarefa", id: "t" + i, titulo: nomes[i], situacao: i < n ? "rodando" : "removida",
                passo: "Etapa de teste", progresso: i === 1 ? 0.6 : null });
    }

    Connections {
        target: s.modelo
        function onEnviar(msg) {
            console.info("card enviou:", JSON.stringify(msg));
            if (msg.t === "mudo")
                s.mandar({ t: "estado", estado: s.modelo.estado, mudo: msg.ligado });
            else if (msg.t === "pedido")
                s.ir("respondendo");
            else if (msg.t === "resposta" || msg.t === "fechar" || msg.t === "acao_erro")
                s.ir("repouso");
            else if (msg.t === "parar") {
                s.tarefas(0);
                s.ir("repouso");
            }
            else if (msg.t === "relogio") {
                const r = s.contagem;
                const agora = Date.now() / 1000;
                if (msg.acao === "pausar") { r.decorrido = agora - r.inicio; r.situacao = "pausado"; }
                if (msg.acao === "continuar") { r.inicio = agora - r.decorrido; r.situacao = "rodando"; }
                if (msg.acao === "parar") r.situacao = "removido";
                s.mandar(r);
            }
            else if (msg.t === "cancelar")
                s.mandar({ t: "tarefa", id: msg.id, situacao: "removida" });
        }
    }

    Connections {
        target: s.modelo
        function onEnergia(ligar) { trocar.ligar = ligar; trocar.restart(); }
    }
    Timer {
        id: trocar
        property bool ligar: false
        interval: 1500
        onTriggered: { s.ir("repouso"); s.modelo.ligado = ligar; s.modelo.trocando = ""; }
    }

    Timer {
        interval: 32; repeat: true; running: s.onda
        onTriggered: {
            s.t += 0.032;
            const fala = Math.max(0, Math.sin(s.t * 2.1)) * (0.6 + 0.4 * Math.sin(s.t * 9));
            const b = [];
            for (let i = 0; i < 24; i++)
                b.push(Math.max(0, Math.min(1, fala * (1 - i / 34) * (0.55 + 0.45 * Math.sin(s.t * 13 + i * 1.7)) + 0.03)));
            s.mandar({ t: "onda", b: b, voz: true });
            if (s.modelo.estado === "ouvindo") {
                const p = "pesquisa o preço do dólar hoje".split(" ");
                s.mandar({ t: "parcial", texto: p.slice(0, Math.floor(s.t * 2) % (p.length + 1)).join(" ") });
            }
        }
    }

    Timer {
        id: resposta
        property string id: ""
        property int i: 0
        interval: 40; repeat: true
        onTriggered: {
            const palavras = s.textoLongo.split(" ");
            if (i < palavras.length) {
                s.mandar({ t: "texto", id: id, acrescenta: (i ? " " : "") + palavras[i++] });
                return;
            }
            stop();
            s.mandar({ t: "texto_fim", id: id, fontes: [{ titulo: "Banco Central: cotações", url: "https://www.bcb.gov.br" }] });
        }
    }

    Timer {
        id: ciclo
        interval: 2500; repeat: true
        onTriggered: {
            s.passo = (s.passo + 1) % s.modelo.estados.length;
            s.ir(s.modelo.estados[s.passo]);
        }
    }

    IpcHandler {
        target: "teste"
        function estado(nome: string): void { ciclo.stop(); s.ir(nome); }
        function ciclo(): void { if (ciclo.running) ciclo.stop(); else ciclo.start(); }
        function energia(): void { s.modelo.alternarEnergia(); }
        function tarefas(n: int): void { s.tarefas(n); }
        function volume(de: int, para: int): void { s.mandar({ t: "volume", de: de, para: para, mudo: false }); }
        function relogio(nome: string, segundos: int): void {
            s.contagem = { t: "relogio", id: "k1", nome: nome, situacao: "rodando", inicio: Date.now() / 1000, duracao: segundos || null, decorrido: 0 };
            s.mandar(s.contagem);
        }
        function olhar(x: int, y: int): void { s.olhar(x, y); }
    }
}
