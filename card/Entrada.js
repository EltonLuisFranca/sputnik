.pragma library
// A chegada do conteúdo de uma vista: `e` vai de 0 a 1, e cada peça começa no seu `atraso` (também de 0 a 1).
function tempo(e, atraso) { return Math.max(0, Math.min(1, (e - atraso) / 0.45)); }

// chega macio
function passo(e, atraso) { return 1 - Math.pow(1 - tempo(e, atraso), 3); }

// passa um pouco do ponto e volta
function pula(e, atraso) {
    const t = tempo(e, atraso) - 1;
    return 1 + 2.9 * t * t * t + 1.9 * t * t;
}
