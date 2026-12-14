#version 440
// Fondo: haces de luz de escenario que se mueven despacio y respiran con la música.
layout(location = 0) in vec2 qt_TexCoord0;
layout(location = 0) out vec4 fragColor;
layout(std140, binding = 0) uniform buf {
    mat4 qt_Matrix;
    float qt_Opacity;
    float time;
    float energy;
    float bass;
    float aspect;
    vec4 tintA;
    vec4 tintB;
};
float hash(vec2 p) { return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
float beam(vec2 p, vec2 from, float ang, float width) {
    vec2 d = p - from;
    vec2 dir = vec2(sin(ang), cos(ang));
    float along = dot(d, dir);
    float side = abs(d.x * dir.y - d.y * dir.x);
    float w = width * (0.15 + along);
    return smoothstep(w, 0.0, side) * smoothstep(-0.05, 0.25, along) * exp(-along * 0.9);
}
void main() {
    vec2 uv = qt_TexCoord0;
    vec2 p = vec2((uv.x - 0.5) * aspect, uv.y);
    float t = time;
    vec3 c = mix(vec3(0.047, 0.028, 0.075), vec3(0.018, 0.010, 0.030), uv.y);
    float e = 0.30 + energy * 0.9;
    c += tintA.rgb * e * 0.55 * beam(p, vec2(-0.62, -0.12), 0.42 + 0.22 * sin(t * 0.21), 0.17);
    c += tintB.rgb * e * 0.50 * beam(p, vec2(0.66, -0.12), -0.46 + 0.20 * sin(t * 0.17 + 1.7), 0.17);
    c += tintA.rgb * e * 0.30 * beam(p, vec2(0.22, -0.15), 0.05 + 0.34 * sin(t * 0.13 + 4.0), 0.12);
    c += tintB.rgb * e * 0.28 * beam(p, vec2(-0.2, -0.15), -0.04 + 0.30 * sin(t * 0.15 + 2.6), 0.12);
    float floorGlow = smoothstep(0.62, 1.05, uv.y);
    c += mix(tintB.rgb, tintA.rgb, uv.x) * floorGlow * (0.06 + bass * 0.22);
    c += (hash(uv * 917.0 + fract(t)) - 0.5) / 160.0;  // evita las bandas en los degradés
    fragColor = vec4(c, 1.0) * qt_Opacity;
}
