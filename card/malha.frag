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

const float LONGE = 5.0;
const int PASSOS = 32;

// Altura do mar em um ponto do chão, em alturas da câmera, e a inclinação dele ali.
vec3 mar(vec2 c) {
    vec3 a = vec3(0.115, 0.085, 0.022);
    vec3 f = vec3(c.x * 0.40 + c.y * 0.18 + tempo * 0.50,
                  c.y * 0.44 - c.x * 0.24 - tempo * 0.38,
                  c.x * 0.85 + c.y * 0.60 + tempo * 0.70);
    vec3 d = a * cos(f);
    return vec3(dot(a, sin(f)), dot(d, vec3(0.40, -0.24, 0.85)), dot(d, vec3(0.18, 0.44, 0.60)));
}

void main() {
    vec2 p = qt_TexCoord0 * tamanho;
    vec2 meio = p - tamanho * 0.5;

    // Na pílula o chão ocupa tudo; no painel aparece o horizonte.
    float grande = smoothstep(40.0, 260.0, tamanho.y);
    float horizonte = tamanho.y * mix(-0.70, 0.10, grande);
    float vao = tamanho.y - horizonte;
    float hexagono = mix(19.0, 40.0, grande);       // largura, em pixels, na beira de baixo
    float fundura = vao / (0.60 * hexagono);
    float desce = (p.y - horizonte) / vao;
    vec2 rumo = vec2(meio.x / hexagono, fundura);   // por onde o raio deste pixel anda no chão

    // Anda pelo raio até tocar o mar: a crista da frente esconde o vale de trás.
    float z0 = 0.6, z = z0;
    bool tocou = false;
    float passo = pow(LONGE / z0, 1.0 / float(PASSOS));
    for (int i = 0; i < PASSOS; i++) {
        z = z0 * passo;
        if (desce * z + mar(rumo * z).x > 1.0) {
            tocou = true;
            break;
        }
        z0 = z;
    }
    float z1 = z;
    for (int i = 0; i < 9; i++) {
        z = 0.5 * (z0 + z1);
        if (desce * z + mar(rumo * z).x > 1.0)
            z1 = z;
        else
            z0 = z;
    }
    vec2 chao = rumo * z;
    vec3 m = mar(chao);

    // Quanto o chão anda por pixel da tela, para um lado e para baixo. É conta exata, e não a
    // diferença entre pixels vizinhos: é o que deixa a linha com a mesma espessura e sem falhas.
    float subida = max(desce + dot(m.yz, rumo), 0.03);
    vec2 dz = -vec2(m.y * z / hexagono, z / vao) / subida;
    vec2 porX = vec2(z / hexagono, 0.0) + rumo * dz.x;
    vec2 porY = rumo * dz.y;

    // Posição dentro do hexágono.
    const vec2 s = vec2(1.0, 1.7320508);
    vec4 centros = floor(vec4(chao, chao - vec2(0.5, 1.0)) / s.xyxy) + 0.5;
    vec4 locais = vec4(chao - centros.xy * s, chao - (centros.zw + 0.5) * s);
    vec2 l = dot(locais.xy, locais.xy) < dot(locais.zw, locais.zw) ? locais.xy : locais.zw;

    // Distância, em pixels, até cada par de lados.
    vec2 n1 = vec2(1.0, 0.0), n2 = vec2(0.5, 0.8660254), n3 = vec2(-0.5, 0.8660254);
    float perto = min(min(
        (0.5 - abs(dot(l, n1))) / length(vec2(dot(porX, n1), dot(porY, n1))),
        (0.5 - abs(dot(l, n2))) / length(vec2(dot(porX, n2), dot(porY, n2)))),
        (0.5 - abs(dot(l, n3))) / length(vec2(dot(porX, n3), dot(porY, n3))));
    float linha = 1.0 - smoothstep(0.15, 1.05, perto);
    float luz = exp(-perto * 0.75);

    // Pontinho nos cantos.
    vec2 a = abs(l);
    vec2 canto = (length(a - vec2(0.0, 0.5773503)) < length(a - vec2(0.5, 0.2886751))
        ? vec2(0.0, 0.5773503) : vec2(0.5, 0.2886751)) * vec2(l.x < 0.0 ? -1.0 : 1.0, l.y < 0.0 ? -1.0 : 1.0);
    vec2 v = l - canto;
    float area = porX.x * porY.y - porY.x * porX.y;
    vec2 naTela = vec2(v.x * porY.y - porY.x * v.y, porX.x * v.y - v.x * porX.y) / (abs(area) + 1e-6);
    float ponto = 1.0 - smoothstep(0.7, 1.7, length(naTela));

    // Some antes de as linhas ficarem juntas demais para o olho separar.
    float aperto = 1.0 / max(length(vec2(porX.y, porY.y)), 1e-4);     // pixels por fileira
    float nitido = smoothstep(2.5, 7.0, aperto);
    float nevoa = tocou ? 1.0 - smoothstep(0.9, LONGE * 0.85, z) : 0.0;
    float crista = smoothstep(-0.16, 0.18, m.x);
    vec3 tom = mix(vec3(0.05, 0.22, 0.58), vec3(0.08, 0.62, 0.70), crista);
    vec3 cor = tom * (linha * 0.80 + luz * 0.10 + ponto * 0.45) * nevoa * nitido * mix(0.45, 1.0, crista)
             + vec3(0.004, 0.006, 0.065);           // azul-marinho quase preto

    // recorte com os cantos do card
    vec2 q = abs(meio) - tamanho * 0.5 + raio;
    float borda = length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - raio;
    float dentro = 1.0 - smoothstep(-1.0, 0.0, borda);

    fragColor = vec4(cor * dentro * forca, 0.0) * qt_Opacity;
}
