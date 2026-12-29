#version 440
// Busto sem rosto. A forma vem pronta; aqui ficam a luz de contorno, os gestos e o que cada estado acende.
layout(location = 0) in vec4 a;     // posição, tipo (0 cabeça, 1 corpo, 2 poeira)
layout(location = 1) in vec4 b;     // normal, sorteio
layout(location = 2) in vec4 c;     // sorteios
layout(location = 0) out vec3 cor;
layout(std140, binding = 0) uniform U {
    mat4 qt_Matrix;
    vec4 geral;     // opacidade, densidade da tela
    vec4 tela;      // tempo, largura, altura, -
    vec4 fig;       // centro x, queixo y, unidade, montagem (0 a 1)
    vec4 tinta;     // cor e brilho geral
    vec4 gesto;     // vira, acena, inclina (radianos), respiração
    vec4 e1;        // ouvindo, voz no microfone, pensando, trabalhando
    vec4 e2;        // falando, respondendo, escrevendo, erro
    vec4 som;       // grave, médio, agudo, dormindo
    vec4 r7;
};

float acaso(float n) { return fract(sin(n * 127.1) * 43758.5453); }
float acaso2(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float risco(float x, float larg) {      // 1 em cima da linha inteira mais próxima
    float d = abs(fract(x + 0.5) - 0.5);
    return exp(-d * d / (larg * larg));
}
mat3 girar(vec3 g) {
    float cy = cos(g.x), sy = sin(g.x), cx = cos(g.y), sx = sin(g.y), cz = cos(g.z), sz = sin(g.z);
    return mat3(cy, 0, -sy, 0, 1, 0, sy, 0, cy) * mat3(1, 0, 0, 0, cx, sx, 0, -sx, cx) * mat3(cz, sz, 0, -sz, cz, 0, 0, 0, 1);
}

void main() {
    float t = tela.x;
    vec3 p = a.xyz, n = b.xyz;
    bool cabeca = a.w < 0.5, poeira = a.w > 1.5;
    float luz = 0.0, quente = 0.0, tam;

    // ── o que acende, na forma parada ──
    if (!poeira) {
        // Voz: anéis que saem dos ouvidos, passam pela cabeça e descem pelos ombros.
        float dOuvido = distance(vec3(abs(p.x), p.yz), vec3(0.36, 0.47, 0.0));
        float anel = risco(dOuvido * 3.2 - t * 1.1, 0.10) * exp(-dOuvido * 0.95);
        quente += e1.x * anel * (0.25 + 1.9 * e1.y);
        quente += e1.x * exp(-dOuvido * dOuvido * 30.0) * (0.4 + e1.y);

        if (cabeca) {
            // Pensando: faixas de luz correndo em volta da cabeça.
            vec3 q = normalize(p - vec3(0.0, 0.52, -0.02));
            for (int i = 0; i < 5; i++) {
                float f = float(i);
                vec3 eixo = normalize(vec3(sin(f * 2.1 + 0.4), 1.4 - f * 0.55, cos(f * 1.7) * 0.6));
                vec3 u = normalize(cross(eixo, vec3(0.3, 0.1, 1.0))), v = cross(eixo, u);
                float alt = dot(q, eixo) - 0.35 * sin(t * 0.35 + f * 1.9);
                float volta = fract(atan(dot(q, v), dot(q, u)) / 6.28318 - t * (0.22 + 0.05 * f) * (mod(f, 2.0) * 2.0 - 1.0));
                quente += e1.z * exp(-alt * alt * 300.0) * (0.16 + 1.7 * pow(volta, 3.0));
            }
            // Trabalhando: globo de latitudes e longitudes girando.
            float lat = asin(clamp(q.y, -1.0, 1.0)) / 3.14159 * 12.0, lon = atan(q.x, q.z) / 6.28318 * 20.0 + t * 0.35;
            float grade = max(risco(lat, 0.055), risco(lon, 0.05) * smoothstep(0.98, 0.8, abs(q.y)));
            float varre = exp(-pow((fract(t * 0.23) * 1.6 - 0.3) - p.y, 2.0) * 60.0);
            quente += e1.w * grade * (0.75 + 1.3 * varre);
        } else {
            quente += e1.z * 0.55 * risco(p.y * 5.0 + 0.6 * p.x * p.x + t * 0.5, 0.10);
            float curvas = risco((p.y + 0.10 * cos(p.x * 3.0)) * 11.0 + t * 0.4, 0.06);
            quente += e1.w * curvas * 0.35;
            // Respondendo e escrevendo: linhas de "texto" descendo pelo peito.
            float ritmo = p.y * 20.0 + t * mix(1.6, 0.7, e2.z), linha = floor(ritmo);
            float bloco = acaso2(vec2(floor(p.x * 13.0 + acaso(linha) * 7.0), linha));
            float letra = step(0.42, bloco) * smoothstep(0.42, 0.25, abs(fract(ritmo) - 0.5));
            quente += max(e2.y, e2.z) * letra * 0.55 * smoothstep(0.8, 0.45, abs(p.x)) * smoothstep(-0.25, -0.45, p.y);
        }
        // Falando: a voz vira uma linha onde seria a boca e ecoa pelo corpo.
        float forca = e2.x * (0.35 + 0.65 * abs(sin(t * 7.3) * sin(t * 4.1 + 1.0)));
        float boca = p.y - 0.20 - 0.045 * forca * sin(p.x * 46.0 + t * 13.0) * cos(p.x * 21.0 - t * 5.0);
        if (cabeca)
            quente += e2.x * 1.7 * exp(-boca * boca * 9000.0) * smoothstep(0.20, 0.08, abs(p.x)) * step(0.0, n.z);
        float dBoca = distance(p, vec3(0.0, 0.20, 0.38));
        quente += forca * 0.8 * risco(dBoca * 3.4 - t * 1.5, 0.11) * exp(-dBoca * 1.5);
    }

    // ── gestos ──
    float resp = gesto.w;
    if (!poeira) {
        mat3 g = girar(gesto.xyz * (cabeca ? 1.0 : smoothstep(-0.32, 0.12, p.y)));
        vec3 eixo = vec3(0.0, -0.05, -0.06);
        p = g * (p - eixo) + eixo;
        n = g * n;
        if (!cabeca) {
            p.y += resp * 0.012 * smoothstep(-0.2, -0.6, p.y);
            p.x *= 1.0 + resp * 0.006;
        }
        p += n * 0.006 * sin(t * (0.8 + c.x) + c.y * 6.28);
        p += n * quente * 0.012;
    } else {
        p.x += 0.10 * sin(t * (0.10 + 0.14 * c.x) + c.y * 6.28);
        p.y += 0.10 * sin(t * (0.08 + 0.12 * c.z) + c.w * 6.28);
    }

    // Erro: a figura se parte em fatias.
    float fatia = floor(p.y * 15.0 + 100.0), passo = floor(t * 9.0);
    float desvio = (acaso2(vec2(fatia, passo)) - 0.5) * step(0.62, acaso2(vec2(passo, fatia * 1.7)));
    p.x += e2.w * desvio * 0.34;

    // ── luz ──
    float frente = clamp(n.z, 0.0, 1.0);
    if (!poeira) {
        float borda = pow(1.0 - frente, 2.6) * smoothstep(-0.34, -0.02, n.z);
        float alto = 0.65 + 0.35 * clamp(n.y + 0.35 * -n.x + 0.3, 0.0, 1.0);
        luz = 0.085 + 1.05 * borda * alto + 0.26 * pow(1.0 - frente, 1.3);
        luz += 0.10 * clamp(0.55 * n.y - 0.45 * n.x, 0.0, 1.0);
        // O pescoço some atrás do queixo.
        if (!cabeca) luz *= 1.0 - smoothstep(-0.01, 0.025, a.y + 0.38 * max(0.0, gesto.y) - 2.0 * a.x * a.x);
        luz *= 1.0 + 0.35 * e1.x + 0.25 * e2.x;
        luz += 0.05 * e1.x * frente + 0.4 * pow(c.z, 60.0);
        luz *= 0.45 + 1.1 * b.w;
        if (!cabeca) quente *= 1.0 - smoothstep(-0.01, 0.025, a.y + 0.38 * max(0.0, gesto.y) - 2.0 * a.x * a.x);
        luz += quente * (0.45 + 0.9 * b.w) * (0.35 + 0.65 * smoothstep(-0.1, 0.35, n.z));
        // Do peito para baixo o corpo se desfaz no escuro.
        float fim = smoothstep(-1.75, -0.65, a.y);
        luz *= fim * (0.6 + 0.4 * step(c.y, fim));
        tam = 1.15 + 1.0 * c.x * c.x + 0.7 * min(quente, 1.0);
    } else {
        luz = (0.05 + 0.45 * pow(c.x, 6.0)) * (0.6 + 0.4 * sin(t * (0.5 + c.z) + c.w * 6.28)) * (1.0 + 0.8 * e1.y * e1.x);
        tam = 1.0 + 1.9 * pow(c.x, 3.0);
    }

    // ── montagem: sobe do mar, de baixo para cima ──
    float ordem = clamp((a.y + 2.0) / 3.0, 0.0, 1.0) * 0.45 + 0.15 * c.w;
    float m = smoothstep(ordem, ordem + 0.40, fig.w);
    float g0 = c.y * 6.28 + (1.0 - m) * 3.0;
    vec3 origem = vec3(p.x * 1.7 + cos(g0) * 0.5, min(-1.35, a.y) - 0.6 * c.z, p.z + sin(g0) * 0.5);
    p = mix(origem, p, m) + vec3(cos(g0), 0.0, sin(g0)) * 0.25 * m * (1.0 - m);
    luz *= mix(0.0, 1.0, smoothstep(0.0, 0.25, m)) * (1.0 + 1.2 * m * (1.0 - m) * 2.0);

    vec3 base = mix(vec3(0.07, 0.36, 1.0), vec3(0.45, 0.82, 1.0), clamp(luz * 0.75, 0.0, 1.0));
    vec3 tom = mix(base, tinta.rgb, clamp(0.25 * step(0.01, e1.x + e2.w) + 0.75 * min(1.0, quente) * step(0.01, e1.x + e2.w) + 0.6 * e2.w, 0.0, 1.0));
    tom = mix(tom, vec3(0.80, 0.96, 1.0), clamp(quente - 0.7, 0.0, 0.55));
    cor = tom * luz * tinta.w * geral.x;

    float persp = 1.0 / (1.0 - p.z * 0.16);
    vec2 px = fig.xy + vec2(p.x, -p.y) * persp * fig.z;
    gl_PointSize = tam * geral.y * clamp(fig.z / 420.0, 0.75, 1.5);
    gl_Position = qt_Matrix * vec4(px, 0.0, 1.0);
}
