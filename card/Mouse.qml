// Onde está o ponteiro, em coordenadas globais. O card só recebe o mouse em cima dele mesmo, então
// a posição vem do Hyprland. Só pergunta quando alguém usa, e mais devagar com o mouse parado.
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland

Scope {
    id: m
    property bool ativo: false
    property bool congelado: false   // só nos testes: posição escolhida à mão
    property real x: 0
    property real y: 0
    property int parado: 0

    function acordar() { parado = 0; }

    Socket {
        id: pedido
        path: Hyprland.requestSocketPath
        parser: SplitParser {
            splitMarker: ""
            onRead: texto => {
                const p = texto.split(",").map(Number);
                if (p.length !== 2 || isNaN(p[0]) || isNaN(p[1]))
                    return;
                m.parado = p[0] === m.x && p[1] === m.y ? m.parado + 1 : 0;
                m.x = p[0];
                m.y = p[1];
                pedido.connected = false;   // fecha antes do Hyprland, que senão vira aviso no log
            }
        }
        onConnectionStateChanged: if (connected) { write("cursorpos"); flush(); }
    }
    Timer {
        interval: m.parado > 30 ? 250 : 50
        repeat: true
        running: m.ativo && !m.congelado
        // o Hyprland fecha a conexão a cada resposta
        onTriggered: { pedido.connected = false; pedido.connected = true; }
    }
}
