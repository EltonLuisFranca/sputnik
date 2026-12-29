#version 440
layout(location = 0) in vec3 cor;
layout(location = 0) out vec4 saida;
void main() {
    float d = length(gl_PointCoord - 0.5) * 2.0;
    saida = vec4(cor * smoothstep(1.0, 0.15, d), 0.0);      // alfa zero: só soma luz
}
