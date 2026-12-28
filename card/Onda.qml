// Onda da voz: faixas espelhadas a partir do centro, com os graves no meio.
// Recebe ~31 quadros por segundo e interpola na taxa do monitor.
import QtQuick

Item {
    id: o
    property var alvo: []
    property bool ativa: false
    property int faixas: 24
    property color cor: "white"
    property real larguraBarra: 3
    property real espaco: 2
    property var niveis: []

    readonly property int barras: faixas * 2 - 1
    implicitWidth: barras * larguraBarra + (barras - 1) * espaco

    function valor(faixa) {
        const n = alvo.length;
        if (!ativa || !n)
            return 0;
        const ini = Math.floor(faixa * n / faixas);
        const fim = Math.max(ini + 1, Math.floor((faixa + 1) * n / faixas));
        let maior = 0;
        for (let i = ini; i < fim; i++)
            maior = Math.max(maior, alvo[i] || 0);
        return Math.min(1, maior);
    }

    FrameAnimation {
        id: quadro
        running: o.visible && (o.ativa || o.niveis.some(v => v > 0.004))
        onTriggered: {
            const k = 1 - Math.exp(-frameTime / 0.028);
            const novos = [];
            for (let i = 0; i < o.faixas; i++) {
                const atual = o.niveis[i] || 0;
                novos.push(atual + (o.valor(i) - atual) * k);
            }
            o.niveis = novos;
        }
    }

    Repeater {
        model: o.barras
        Rectangle {
            required property int index
            readonly property int faixa: Math.abs(index - (o.faixas - 1))
            x: (o.width - o.implicitWidth) / 2 + index * (o.larguraBarra + o.espaco)
            width: o.larguraBarra
            height: Math.max(o.larguraBarra, (o.niveis[faixa] || 0) * o.height)
            y: (o.height - height) / 2
            radius: width / 2
            color: o.cor
        }
    }
}
