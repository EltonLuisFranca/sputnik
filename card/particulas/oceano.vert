#version 440
// Mar de pontos: uma grade em perspectiva sobre a soma de algumas ondas. A linha do horizonte e a
// silhueta da figura chegam em p1 para o mar passar por trás dela.
layout(location = 0) in vec4 a;     // coluna, linha, -, tipo
layout(location = 1) in vec4 b;
layout(location = 2) in vec4 c;
layout(location = 0) out vec3 cor;
layout(std140, binding = 0) uniform U {
    mat4 qt_Matrix;
    vec4 geral;     // opacidade, densidade da tela
    vec4 tela;      // tempo, largura, altura, horizonte (0 a 1)
    vec4 fig;       // centro x, queixo y, unidade (tudo em pontos da tela), presença
    vec4 tinta;     // cor do reflexo e intensidade
    vec4 mov;       // agitação, entrada (0 a 1), -, -
    vec4 r4, r5, r6, r7;
};

vec3 onda(vec2 p, vec2 dir, float comprimento, float altura, float fase, inout vec2 inclina) {
    float k = 6.28318 / comprimento;
    float f = k * dot(dir, p) - sqrt(k * 1.1) * tela.x + fase;
    float s = sin(f), q = cos(f);
    inclina += dir * k * altura * q;
    return vec3(dir.x * altura * 0.8 * q, altura * s, dir.y * altura * 0.8 * q);
}

float silhueta(vec2 px) {
    vec2 q = vec2(abs(px.x - fig.x), fig.y - px.y) / fig.z;     // y para cima, queixo em 0
    float cabeca = 1.0 - smoothstep(0.92, 1.04, length(vec2(q.x / 0.35, (q.y - 0.5) / 0.5)));
    float ombro = mix(0.17, 0.97, smoothstep(-0.17, -0.62, q.y));
    float macio = 0.02 + 0.45 * smoothstep(-0.8, -1.8, q.y);      // embaixo, sem contorno, a sombra também se desfaz
    float corpo = (1.0 - smoothstep(ombro - 0.02, ombro - 0.02 + macio, q.x)) * step(q.y, 0.1);
    return max(cabeca, corpo) * fig.w;
}

void main() {
    float t = tela.x, larg = tela.y, alt = tela.z, hor = tela.w * alt;
    vec2 px;
    float tam, luz;
    vec3 tom;
    if (a.w > 0.5) {                                    // céu
        px = vec2(a.x * larg, a.y * a.y * hor * 0.98);
        tam = 1.0 + 1.3 * b.w * b.w;
        luz = (0.10 + 0.5 * pow(c.x, 5.0)) * (0.65 + 0.35 * sin(t * (0.4 + c.y) + c.z * 6.28));
        luz *= mix(0.4, 1.0, a.y);
        tom = mix(vec3(0.15, 0.35, 0.9), vec3(0.6, 0.8, 1.0), c.x * c.x);
    } else {
        // Linhas concentradas perto do horizonte, como a perspectiva faz.
        float z = 1.0 / mix(0.018, 1.50, pow(a.y, 1.75)); // a primeira linha fica abaixo da tela;
        float foco = (alt - hor);                       // distância 1 cai no rodapé
        float meia = larg * 0.5 / foco * 1.25;
        vec2 chao = vec2((a.x * 2.0 - 1.0) * meia * z, z);
        vec2 inclina = vec2(0.0);
        float ag = 1.0 + mov.x;
        vec2 p = chao * 1.0;
        vec3 d = onda(p, normalize(vec2(0.25, -1.0)), 2.6, 0.090 * ag, 0.0, inclina)
               + onda(p, normalize(vec2(-0.55, -0.8)), 1.6, 0.060 * ag, 1.7, inclina)
               + onda(p, normalize(vec2(0.9, -0.45)), 0.95, 0.032 * ag, 4.1, inclina)
               + onda(p, normalize(vec2(-0.95, 0.2)), 0.48, 0.013 * ag, 2.6, inclina)
               + onda(p, normalize(vec2(0.1, -1.0)), 7.3, 0.09, 5.2, inclina);
        vec3 w = vec3(chao.x + d.x, d.y, max(0.35, chao.y + d.z));
        px = vec2(larg * 0.5 + w.x / w.z * foco, hor + (1.0 - w.y * 1.25) / w.z * foco);
        float crista = smoothstep(-0.16, 0.20, d.y);
        float brilho = pow(clamp(0.5 + inclina.y * 0.9 + inclina.x * 0.35, 0.0, 1.0), 2.5);
        float longe = smoothstep(55.0, 6.0, z);
        tam = clamp(3.4 / sqrt(z), 1.25, 3.2) * (0.75 + 0.6 * c.x);
        luz = (0.17 + 0.62 * crista * crista + 1.5 * brilho * crista) * (0.45 + 0.55 * longe) * (0.55 + 0.9 * c.y);
        luz += 0.55 * pow(c.z, 40.0) * (0.5 + 0.5 * sin(t * 2.0 + c.w * 40.0));    // faíscas
        luz *= 1.0 - 0.72 * smoothstep(fig.y + 0.8 * fig.z, fig.y + 2.0 * fig.z, px.y);
        tom = mix(vec3(0.02, 0.16, 0.75), vec3(0.10, 0.48, 1.0), crista);
        tom = mix(tom, vec3(0.62, 0.90, 1.0), brilho * crista * 0.75);
        // A figura ilumina a água em volta dela.
        float reflexo = exp(-pow(max(0.0, abs(px.x - fig.x) / fig.z - 0.9) / 0.55, 2.0));
        luz *= 1.0 + 0.9 * reflexo * fig.w;
        tom = mix(tom, tinta.rgb, clamp(reflexo * tinta.w * fig.w, 0.0, 0.8));
        luz *= smoothstep(a.y - 0.35, a.y + 0.15, mov.y * 1.4 - 0.1 * c.x);        // entra do horizonte para cá
    }
    luz *= (1.0 - silhueta(px)) * mov.y;
    cor = tom * luz * geral.x;
    gl_PointSize = tam * geral.y;
    gl_Position = qt_Matrix * vec4(px, 0.0, 1.0);
}
