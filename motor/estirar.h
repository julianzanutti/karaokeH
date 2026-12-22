// Tono y velocidad en vivo (4.0). Antes cada combinación se armaba con ffmpeg y había que esperar unos 25 segundos.
//
// Es un "phase vocoder" que lee las pistas directo de la memoria, así que puede pararse en cualquier punto del tema:
// el sonido sale sin demora y la posición es exacta. Aprovecha que las pistas vienen separadas:
//
//   voz (principal + coros) ─┐  ventana larga, fases atadas a cada pico   ┐
//   bajo + guitarras/teclas ─┤  (los armónicos de una nota van juntos)    ├─► se relee más rápido o más lento = tono
//   batería ─────────────────┴─ ventana corta, solo velocidad (no tiene nota)
//
// Los golpes (rasguidos, bombo, redoblante) se buscan al cargar. Alrededor de cada uno el tema avanza a velocidad normal
// y la diferencia se reparte en lo que suena entre golpe y golpe: por eso no se desarman aunque se toque al 50 %.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <vector>

struct Fft {  // Stockham radix 4 (y un último paso radix 2), parte real e imaginaria por separado
    int n = 0;
    std::vector<float> wr, wi, tr, ti;
    void setup(int size) {
        n = size;
        wr.resize(n); wi.resize(n); tr.resize(n); ti.resize(n);
        for (int k = 0; k < n; k++) {
            double a = -2 * 3.14159265358979323846 * k / n;
            wr[k] = (float)std::cos(a);
            wi[k] = (float)std::sin(a);
        }
    }
    void run(float* re, float* im) {
        float *xr = re, *xi = im, *yr = tr.data(), *yi = ti.data();
        int m = n, s = 1;
        while (m >= 4) {
            int n1 = m / 4;
            for (int p = 0; p < n1; p++) {
                int k = p * s;
                float ar = wr[k], ai = wi[k], br = wr[2 * k], bi = wi[2 * k], cr = wr[3 * k], ci = wi[3 * k];
                const float *x0r = xr + s * p, *x0i = xi + s * p, *x1r = x0r + s * n1, *x1i = x0i + s * n1;
                const float *x2r = x1r + s * n1, *x2i = x1i + s * n1, *x3r = x2r + s * n1, *x3i = x2i + s * n1;
                float *y0r = yr + s * 4 * p, *y0i = yi + s * 4 * p, *y1r = y0r + s, *y1i = y0i + s;
                float *y2r = y1r + s, *y2i = y1i + s, *y3r = y2r + s, *y3i = y2i + s;
                for (int q = 0; q < s; q++) {
                    float pr = x0r[q] + x2r[q], pi = x0i[q] + x2i[q], mr = x0r[q] - x2r[q], mi = x0i[q] - x2i[q];
                    float qr = x1r[q] + x3r[q], qi = x1i[q] + x3i[q], jr = x3i[q] - x1i[q], ji = x1r[q] - x3r[q];
                    y0r[q] = pr + qr; y0i[q] = pi + qi;
                    float ur = mr - jr, ui = mi - ji;
                    y1r[q] = ur * ar - ui * ai; y1i[q] = ur * ai + ui * ar;
                    ur = pr - qr; ui = pi - qi;
                    y2r[q] = ur * br - ui * bi; y2i[q] = ur * bi + ui * br;
                    ur = mr + jr; ui = mi + ji;
                    y3r[q] = ur * cr - ui * ci; y3i[q] = ur * ci + ui * cr;
                }
            }
            std::swap(xr, yr); std::swap(xi, yi);
            m /= 4; s *= 4;
        }
        if (m == 2) {
            for (int q = 0; q < s; q++) {
                float ar = xr[q], ai = xi[q], br = xr[q + s], bi = xi[q + s];
                yr[q] = ar + br; yi[q] = ai + bi;
                yr[q + s] = ar - br; yi[q + s] = ai - bi;
            }
            std::swap(xr, yr); std::swap(xi, yi);
        }
        if (xr != re) { memcpy(re, xr, (size_t)n * 4); memcpy(im, xi, (size_t)n * 4); }
    }
};

// ------------------------------------------------------------------ golpes
typedef std::vector<int64_t> Hits;

// Busca los ataques en un sonido mono: subidas bruscas del espectro, afinadas después al lugar justo.
static Hits findHits(const std::vector<float>& x, double sr, float strict) {
    const int W = 1024, H = 256;
    Hits out;
    int64_t frames = ((int64_t)x.size() - W) / H;
    if (frames < 8) return out;
    Fft f;
    f.setup(W);
    std::vector<float> win(W), re(W), im(W), prev[2], flux((size_t)frames, 0.f);
    for (int i = 0; i < W; i++) win[i] = (float)(0.5 - 0.5 * std::cos(2 * 3.14159265358979323846 * i / W));
    for (auto& p : prev) p.assign(W / 2, 0.f);
    // de a dos cuadros por transformada: uno en la parte real y otro en la imaginaria
    std::vector<float> a(W / 2), b(W / 2);
    for (int64_t t = 0; t < frames; t += 2) {
        const float *p0 = x.data() + t * H, *p1 = x.data() + std::min(t + 1, frames - 1) * H;
        for (int i = 0; i < W; i++) { re[i] = p0[i] * win[i]; im[i] = p1[i] * win[i]; }
        f.run(re.data(), im.data());
        for (int k = 1; k < W / 2; k++) {
            float r1 = re[k], i1 = im[k], r2 = re[W - k], i2 = im[W - k];
            float ar = r1 + r2, ai = i1 - i2, br = i1 + i2, bi = r2 - r1;
            a[k] = std::log1p(30 * std::sqrt(ar * ar + ai * ai));
            b[k] = std::log1p(30 * std::sqrt(br * br + bi * bi));
        }
        // la subida se mide contra dos cuadros antes (10 ms): un ataque de guitarra no es instantáneo
        float s0 = 0, s1 = 0;
        for (int k = 1; k < W / 2; k++) {
            s0 += std::max(0.f, a[k] - prev[0][k]);
            s1 += std::max(0.f, b[k] - prev[1][k]);
        }
        flux[(size_t)t] = s0 / (W / 2);
        if (t + 1 < frames) flux[(size_t)t + 1] = s1 / (W / 2);
        std::swap(prev[0], a);
        std::swap(prev[1], b);
    }
    std::vector<float> sorted(flux);
    std::nth_element(sorted.begin(), sorted.begin() + sorted.size() * 98 / 100, sorted.end());
    float top = sorted[sorted.size() * 98 / 100];
    if (top < 0.02f) return out;
    const int R = (int)(0.1 * sr / H), D = (int)(0.02 * sr / H);
    int64_t last = -(int64_t)sr;
    double sum = 0;
    for (int64_t t = 0; t < std::min<int64_t>(frames, R); t++) sum += flux[(size_t)t];
    int64_t lo = 0, hi = std::min<int64_t>(frames, R);
    for (int64_t t = 0; t < frames; t++) {
        while (hi < std::min(frames, t + R)) sum += flux[(size_t)hi++];
        while (lo < t - R) sum -= flux[(size_t)lo++];
        float v = flux[(size_t)t], mean = (float)(sum / (double)(hi - lo));
        if (v < strict * top || v < mean * 1.6f) continue;
        bool peak = true;
        for (int64_t j = std::max<int64_t>(0, t - D); j <= std::min(frames - 1, t + D) && peak; j++) peak = flux[(size_t)j] <= v;
        if (!peak) continue;
        // el lugar justo: donde más crece la energía de a tramitos de 1,3 ms
        const int S = 64;
        int64_t from = std::max<int64_t>(S, t * H), to = std::min<int64_t>((int64_t)x.size() - S, t * H + W);
        float before = 1e-7f, best = -1;
        int64_t at = t * H + W / 2;
        for (int64_t i = from; i < to; i += S) {
            float e = 0;
            for (int k = 0; k < S; k++) e += x[(size_t)(i + k)] * x[(size_t)(i + k)];
            float rise = e - before * 1.5f;
            if (rise > best) { best = rise; at = i; }
            before = before * 0.7f + e * 0.3f;
        }
        if (at - last < (int64_t)(0.045 * sr)) continue;
        out.push_back(at);
        last = at;
    }
    return out;
}

// ------------------------------------------------------------------ un grupo de pistas que se estira junto
struct Lane {
    int part = 0, N = 4096, H = 1024, M = 0;
    bool drums = false, voice = false;
    double pre = 0, post = 0;
    Fft fft;
    std::vector<float> win, zr, zi, X[4], P[4], Y[4], mag, gain, lr, li;  // X, P, Y: L re, L im, R re, R im
    std::vector<int> peak;
    int64_t next = 0, lastIn = INT64_MIN, zone = -1;
    bool fresh = true;

    void setup(int partId, int size, double sr, bool isDrums, bool isVoice) {
        part = partId; N = size; H = N / 4; M = N / 2 + 1;
        drums = isDrums; voice = isVoice;
        pre = N / 2;
        post = (drums ? 0.030 : 0.020) * sr;
        fft.setup(N);
        win.resize(N); zr.resize(N); zi.resize(N); lr.resize(N); li.resize(N);
        for (int i = 0; i < N; i++) win[i] = (float)(0.5 - 0.5 * std::cos(2 * 3.14159265358979323846 * i / N));
        for (int c = 0; c < 4; c++) { X[c].assign(M, 0.f); P[c].assign(M, 0.f); Y[c].assign(M, 0.f); }
        mag.assign(M, 0.f); gain.assign(M, 1.f);
        peak.assign(M, 0);
        reset(0);
    }
    void reset(double rp) {
        next = (int64_t)std::floor((rp - N / 2) / H) * H + H;
        fresh = true;
        lastIn = INT64_MIN;
        zone = -1;
    }
    int64_t done() const { return next - N / 2; }  // hasta dónde está completa la salida

    // Del lugar "parejo" en el tema al que de verdad se lee: cerca de un golpe se avanza a velocidad normal
    double place(const Hits* hits, double L, double r, int64_t& id) const {
        id = -1;
        if (!hits || hits->empty() || std::abs(r - 1) < 1e-4) return L;
        size_t i = (size_t)(std::upper_bound(hits->begin(), hits->end(), (int64_t)L) - hits->begin());
        const double wide = 24000;
        bool ha = i > 0, hb = i < hits->size();
        double a = ha ? (double)(*hits)[i - 1] : L - wide, b = hb ? (double)(*hits)[i] : L + wide;
        if (ha && b - a > 2 * wide) {  // hueco largo: la diferencia se devuelve enseguida, no de a poco
            if (L < a + wide) { b = a + wide; hb = false; }
            else if (L > b - wide) { a = b - wide; ha = false; }
            else return L;
        }
        double s = std::min(1.0, 0.7 * (b - a) / ((pre + post) * std::max(1.0, r)));
        double x0 = a, y0 = a, x1 = b, y1 = b;
        if (ha) { x0 = a + r * post * s; y0 = a + post * s; if (L <= x0) { id = (int64_t)i - 1; return a + (L - a) / r; } }
        if (hb) { x1 = b - r * pre * s; y1 = b - pre * s; if (L >= x1) { id = (int64_t)i; return b - (b - L) / r; } }
        return x1 > x0 ? y0 + (y1 - y0) * (L - x0) / (x1 - x0) : L;
    }

    template <class Src> void spectrum(Src& src, int64_t center, std::vector<float>* S) {
        src(part, center - N / 2, N, zr.data(), zi.data());
        for (int i = 0; i < N; i++) { zr[i] *= win[i]; zi[i] *= win[i]; }
        fft.run(zr.data(), zi.data());
        float *a = S[0].data(), *b = S[1].data(), *c = S[2].data(), *d = S[3].data();
        a[0] = zr[0]; b[0] = 0; c[0] = zi[0]; d[0] = 0;
        a[N / 2] = zr[N / 2]; b[N / 2] = 0; c[N / 2] = zi[N / 2]; d[N / 2] = 0;
        for (int k = 1; k < N / 2; k++) {
            float r1 = zr[k], i1 = zi[k], r2 = zr[N - k], i2 = zi[N - k];
            a[k] = 0.5f * (r1 + r2); b[k] = 0.5f * (i1 - i2);
            c[k] = 0.5f * (i1 + i2); d[k] = 0.5f * (r2 - r1);
        }
    }

    // Un cuadro más, sumado a la salida (acL, acR: anillos de tamaño mask+1). L: lugar parejo; r: avance por muestra
    template <class Src> void frame(Src& src, const Hits* hits, double L, double r, double p, float* acL, float* acR, int64_t mask) {
        int64_t id;
        int64_t in = (int64_t)std::floor(place(hits, L, r, id) + 0.5);
        if (!fresh && in - H == lastIn) for (int c = 0; c < 4; c++) std::swap(P[c], X[c]);
        else if (!fresh) spectrum(src, in - H, P);
        spectrum(src, in, X);
        lastIn = in;
        bool enter = id >= 0 && id != zone;
        if (id >= 0) zone = id;
        float *xa = X[0].data(), *xb = X[1].data(), *xc = X[2].data(), *xd = X[3].data();
        if (fresh || (enter && drums)) {
            for (int c = 0; c < 4; c++) memcpy(Y[c].data(), X[c].data(), (size_t)M * 4);
            fresh = false;
        } else {
            for (int k = 0; k < M; k++) mag[k] = xa[k] * xa[k] + xb[k] * xb[k] + xc[k] * xc[k] + xd[k] * xd[k];
            // al llegar a un ataque, lo que empieza ahí arranca con su fase original; lo que venía sonando sigue
            bool atk = enter;
            if (atk) {
                spectrum(src, in + N / 2 + N / 4, Y0());
                for (int k = 0; k < M; k++) gain[k] = Q[0][k] * Q[0][k] + Q[1][k] * Q[1][k] + Q[2][k] * Q[2][k] + Q[3][k] * Q[3][k];
            }
            int np = 0;
            for (int k = 2; k < M - 2; k++)
                if (mag[k] > mag[k - 1] && mag[k] >= mag[k + 1] && mag[k] > mag[k - 2] && mag[k] >= mag[k + 2]) peak[np++] = k;
            if (!np) peak[np++] = M / 2;
            int from = 0;
            for (int j = 0; j < np; j++) {
                int k0 = peak[j], to = M;
                if (j + 1 < np) {  // el límite entre dos picos: el punto más bajo que los separa
                    to = k0 + 1;
                    for (int k = k0 + 1; k < peak[j + 1]; k++) if (mag[k] < mag[to]) to = k;
                }
                float cr = 0, ci = 0;
                bool restart = false;
                if (atk) {
                    float e0 = 0, e1 = 0;
                    for (int k = from; k < to; k++) { e0 += mag[k]; e1 += gain[k]; }
                    restart = e1 > 4 * e0;
                }
                if (!restart)
                    for (int k = std::max(0, k0 - 1); k <= std::min(M - 1, k0 + 1); k++)
                        for (int c = 0; c < 4; c += 2) {
                            float yr = Y[c][k], yi = Y[c + 1][k], pr = P[c][k], pi = P[c + 1][k];
                            cr += yr * pr + yi * pi;
                            ci += yi * pr - yr * pi;
                        }
                float len = std::sqrt(cr * cr + ci * ci);
                if (len > 1e-12f) { cr /= len; ci /= len; } else { cr = 1; ci = 0; }
                float *ya = Y[0].data(), *yb = Y[1].data(), *yc = Y[2].data(), *yd = Y[3].data();
                for (int k = from; k < to; k++) {
                    ya[k] = xa[k] * cr - xb[k] * ci; yb[k] = xa[k] * ci + xb[k] * cr;
                    yc[k] = xc[k] * cr - xd[k] * ci; yd[k] = xc[k] * ci + xd[k] * cr;
                }
                from = to;
            }
        }
        bool form = voice && std::abs(p - 1) > 0.03;
        if (form) formants(p);
        int top = p > 1 ? std::min(M, (int)((M - 1) / p)) : M;  // lo que al subir el tono quedaría arriba de lo audible
        std::fill(zr.begin(), zr.end(), 0.f);
        std::fill(zi.begin(), zi.end(), 0.f);
        for (int k = 0; k < top; k++) {  // vuelta: la inversa es la directa con las partes cruzadas
            float g = form ? gain[k] : 1.f, a = Y[0][k] * g, b = Y[1][k] * g, c = Y[2][k] * g, d = Y[3][k] * g;
            zr[k] = a - d; zi[k] = b + c;
            if (k && k < N / 2) { zr[N - k] = a + d; zi[N - k] = c - b; }
        }
        fft.run(zi.data(), zr.data());
        const float k = 1.f / (1.5f * N);
        for (int i = 0; i < N; i++) {
            int64_t o = (next - N / 2 + i) & mask;
            float g = win[i] * k;
            acL[o] += zr[i] * g;
            acR[o] += zi[i] * g;
        }
        next += H;
    }

    // Que la voz no quede "de ardilla": se corrige el timbre (la forma del espectro) para que quede donde estaba
    void formants(double p) {
        for (int k = 0; k < M; k++)
            lr[k] = 0.5f * std::log(Y[0][k] * Y[0][k] + Y[1][k] * Y[1][k] + Y[2][k] * Y[2][k] + Y[3][k] * Y[3][k] + 1e-9f);
        for (int k = 1; k < N / 2; k++) lr[N - k] = lr[k];
        std::fill(li.begin(), li.end(), 0.f);
        fft.run(lr.data(), li.data());
        const int cut = N / 60;  // ~1,4 ms: más chico que el período de la nota más aguda que se canta
        for (int i = 0; i < N; i++) {
            int q = std::min(i, N - i);
            float w = q >= cut ? 0.f : 0.5f + 0.5f * std::cos((float)(3.14159265358979323846 * q / cut));
            lr[i] *= w / N;
            li[i] = 0;
        }
        fft.run(lr.data(), li.data());
        for (int k = 0; k < M; k++) {
            float at = (float)(k * p);
            int j = std::min(M - 2, (int)at);
            float f = std::min(1.f, at - j), e = lr[j] + (lr[j + 1] - lr[j]) * f;
            gain[k] = std::exp(std::max(-2.2f, std::min(1.4f, e - lr[k])));
        }
    }
    std::vector<float> Q[4];
    std::vector<float>* Y0() { for (auto& q : Q) if ((int)q.size() != M) q.assign(M, 0.f); return Q; }
};

// ------------------------------------------------------------------ salida: relee lo estirado a la velocidad que da el tono
struct Reader {
    static const int TAPS = 32, PH = 512;
    std::vector<float> h;
    Reader() {
        const double PI_ = 3.14159265358979323846, beta = 8.5, cut = 0.96;
        auto i0 = [](double x) { double s = 1, t = 1; for (int k = 1; k < 40; k++) { t *= (x / 2 / k) * (x / 2 / k); s += t; } return s; };
        h.resize((size_t)(PH + 1) * TAPS);
        for (int p = 0; p <= PH; p++) {
            double sum = 0;
            for (int k = 0; k < TAPS; k++) {
                double x = (k - TAPS / 2 + 1) - (double)p / PH, u = x / (TAPS / 2);
                double w = std::abs(u) < 1 ? i0(beta * std::sqrt(1 - u * u)) / i0(beta) : 0;
                double s = std::abs(x) < 1e-9 ? cut : std::sin(PI_ * x * cut) / (PI_ * x);
                h[(size_t)p * TAPS + k] = (float)(s * w);
                sum += s * w;
            }
            for (int k = 0; k < TAPS; k++) h[(size_t)p * TAPS + k] /= (float)sum;
        }
    }
};

struct Group {  // las pistas que comparten tono: se suman antes de releerlas
    static const int64_t SIZE = 1 << 15, MASK = SIZE - 1;
    std::vector<float> l = std::vector<float>(SIZE, 0.f), r = std::vector<float>(SIZE, 0.f);
    std::vector<Lane*> lanes;
    double rp = 0;       // por dónde va la lectura
    int64_t clean = 0;   // hasta dónde ya se borró
    void reset() {
        std::fill(l.begin(), l.end(), 0.f);
        std::fill(r.begin(), r.end(), 0.f);
        rp = 0;
        clean = -Reader::TAPS;
        for (auto* x : lanes) x->reset(rp - Reader::TAPS);
    }
    // n muestras a partir del lugar `pos` del tema, sumadas a out (estéreo intercalado)
    template <class Src, class HitsOf> void pull(float* out, int n, double pos, double tempo, double p, Src& src, HitsOf& hitsOf, const Reader& rd) {
        const double step = tempo / p;  // cuánto avanza el tema por cada muestra estirada
        const int64_t need = (int64_t)std::ceil(rp + p * n) + Reader::TAPS / 2 + 1;
        for (auto* x : lanes)
            while (x->done() < need) {
                // al arrancar, los cuadros de antes van a velocidad normal: así entra en fase con lo que ya sonaba
                double d = (double)x->next - rp, v = d < 0 ? 1.0 : step;
                x->frame(src, hitsOf(x->part), pos + d * v, v, p, l.data(), r.data(), MASK);
            }
        bool whole = p == 1 && rp == std::floor(rp);
        for (int i = 0; i < n; i++) {
            double at = rp + p * i;
            int64_t b = (int64_t)std::floor(at);
            if (whole) { out[2 * i] += l[b & MASK]; out[2 * i + 1] += r[b & MASK]; continue; }
            float f = (float)((at - (double)b) * Reader::PH);
            int ph = (int)f;
            f -= ph;
            const float *h0 = &rd.h[(size_t)ph * Reader::TAPS], *h1 = h0 + Reader::TAPS;
            float a = 0, c = 0;
            int64_t s = b - Reader::TAPS / 2 + 1;
            for (int k = 0; k < Reader::TAPS; k++) {
                float g = h0[k] + (h1[k] - h0[k]) * f;
                a += l[(s + k) & MASK] * g;
                c += r[(s + k) & MASK] * g;
            }
            out[2 * i] += a;
            out[2 * i + 1] += c;
        }
        rp += p * n;
        for (int64_t to = (int64_t)std::floor(rp) - Reader::TAPS; clean < to; clean++) l[clean & MASK] = r[clean & MASK] = 0;
    }
};
