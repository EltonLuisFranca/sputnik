#version 440
// Fundo do card: grade de quadradinhos quase preta, com ondas roxas e azuis passando.
// Depois de editar, nesta pasta: /usr/lib/qt6/bin/qsb --glsl "300 es,330" -o grade.frag.qsb grade.frag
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

const float CASA = 6.0;

float onda(vec2 p, vec2 dir, float comprimento, float velocidade) {
    float s = 0.5 + 0.5 * sin(dot(p, normalize(dir)) * 6.2832 / comprimento - tempo * velocidade);
    return s * s;
}

void main() {
    vec2 p = qt_TexCoord0 * tamanho;
    vec2 meio = p - tamanho * 0.5;
    // a grade parte do centro, para não "andar" enquanto o card cresce
    vec2 casa = floor(meio / CASA);
    vec2 centro = (casa + 0.5) * CASA;

    float curva = 9.0 * sin(centro.y * 0.045 + tempo * 0.35);
    float roxa = onda(centro + vec2(curva, 0.0), vec2(1.0, 0.45), 290.0, 0.80);
    float azul = onda(centro - vec2(curva, 0.0), vec2(-1.0, 0.6), 360.0, 0.60);
    float brilho = clamp(roxa + azul, 0.0, 1.0);

    float lado = mix(0.7, 2.0, brilho);          // metade do lado do quadradinho
    vec2 d = abs(meio - centro);
    float quadrado = 1.0 - smoothstep(lado - 0.5, lado + 0.5, max(d.x, d.y));

    vec3 cor = vec3(0.055) + vec3(0.50, 0.20, 0.95) * roxa * 0.55 + vec3(0.12, 0.42, 1.0) * azul * 0.55;

    // recorte com os cantos do card
    vec2 q = abs(meio) - tamanho * 0.5 + raio;
    float borda = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - raio;
    float dentro = 1.0 - smoothstep(-5.0, -1.5, borda);

    fragColor = vec4(cor * quadrado * dentro * forca, 0.0) * qt_Opacity;   // soma luz sobre o preto
}
