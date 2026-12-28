#version 440
// Fundo do card: malha de hexágonos em perspectiva, ondulando como um mar escuro.
// Depois de editar, nesta pasta: /usr/lib/qt6/bin/qsb --glsl "300 es,330" -o malha.frag.qsb malha.frag
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float tempo;
    float forca;
    float raio;
    vec2 tamanho;
};

const float LONGE = 6.0;
const int PASSOS = 32;

// Altura do mar em um ponto do chão, medida em alturas da câmera.
float altura(vec2 c) {
    return 0.115 * sin(c.x * 0.34 + c.y * 0.15 + tempo * 0.55)
         + 0.085 * sin(c.y * 0.36 - c.x * 0.19 - tempo * 0.42)
         + 0.025 * sin(c.x * 0.70 + c.y * 0.55 + tempo * 0.80);
}

void main() {
    vec2 p = qt_TexCoord0 * tamanho;
    vec2 meio = p - tamanho * 0.5;

    // Na pílula o chão ocupa tudo; no painel aparece o horizonte.
    float grande = smoothstep(40.0, 260.0, tamanho.y);
    float horizonte = tamanho.y * mix(-0.55, 0.12, grande);
    float vao = tamanho.y - horizonte;
    float hexagono = mix(15.0, 30.0, grande);       // largura, em pixels, na beira de baixo
    float fundura = vao / (0.62 * hexagono);
    float desce = (p.y - horizonte) / vao;

    // Anda pelo raio do pixel até tocar o mar: a crista da frente esconde o vale de trás.
    float z0 = 0.55, z1 = z0;
    bool tocou = false;
    float passo = pow(LONGE / z0, 1.0 / float(PASSOS));
    for (int i = 0; i < PASSOS; i++) {
        z1 = z0 * passo;
        if (1.0 - desce * z1 < altura(vec2(meio.x * z1 / hexagono, fundura * z1))) {
            tocou = true;
            break;
        }
        z0 = z1;
    }
    for (int i = 0; i < 6; i++) {
        float zm = 0.5 * (z0 + z1);
        if (1.0 - desce * zm < altura(vec2(meio.x * zm / hexagono, fundura * zm)))
            z1 = zm;
        else
            z0 = zm;
    }
    vec2 chao = vec2(meio.x * z1 / hexagono, fundura * z1);

    // Distância até a borda do hexágono e até o canto mais próximo.
    const vec2 s = vec2(1.0, 1.7320508);
    vec4 centros = floor(vec4(chao, chao - vec2(0.5, 1.0)) / s.xyxy) + 0.5;
    vec4 locais = vec4(chao - centros.xy * s, chao - (centros.zw + 0.5) * s);
    vec2 l = abs(dot(locais.xy, locais.xy) < dot(locais.zw, locais.zw) ? locais.xy : locais.zw);
    float ate_borda = 0.5 - max(dot(l, s * 0.5), l.x);
    float ate_canto = min(length(l - vec2(0.0, 0.57735)), length(l - vec2(0.5, 0.288675)));

    float pixel = max(fwidth(ate_borda), 0.0001);   // quanto do chão cabe num pixel
    float linha = (1.0 - smoothstep(0.2, 1.1, ate_borda / pixel)) * clamp(0.32 / pixel, 0.0, 1.0);
    float canto = (1.0 - smoothstep(0.8, 1.9, ate_canto / pixel)) * clamp(0.12 / pixel, 0.0, 1.0);

    float nevoa = tocou ? 1.0 - smoothstep(1.0, LONGE * 0.8, z1) : 0.0;
    float crista = smoothstep(-0.16, 0.20, altura(chao));
    vec3 tom = mix(vec3(0.06, 0.24, 0.62), vec3(0.10, 0.72, 0.78), crista);
    vec3 cor = tom * (linha * 0.62 + canto * 0.5) * nevoa * mix(0.45, 1.0, crista)
             + vec3(0.005, 0.008, 0.075);           // azul-marinho quase preto

    // recorte com os cantos do card
    vec2 q = abs(meio) - tamanho * 0.5 + raio;
    float borda = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - raio;
    float dentro = 1.0 - smoothstep(-1.0, 0.0, borda);

    fragColor = vec4(cor * dentro * forca, 0.0) * qt_Opacity;
}
