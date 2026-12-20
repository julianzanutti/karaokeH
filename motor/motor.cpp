// KaraokeH: motor de sonido nativo.
//
//   pistas (FLAC o PCM que va creciendo) ─► mezcla con perillas ─┐
//   avance del tema, sonidos de menú ─────────────────────────────┤
//   micrófonos (WASAPI) y celulares ─► paso alto ─► filtro de ruido + afinador ─► bus de voces
//        bus ─► anti-acople ─► limitador ─► retorno + eco ─────────┴─► limitador final ─► parlantes
//
// Hilos: el de audio (no reserva memoria ni espera a nadie), uno de análisis (nota de cada voz, acoples, espectro)
// y uno de carga (disco). La app (Python) llama a las funciones ke_* desde un solo hilo.
#define NOMINMAX
#define MINIAUDIO_IMPLEMENTATION
#define MA_NO_ENCODING
#define MA_NO_ENGINE
#define MA_NO_NODE_GRAPH
#define MA_NO_RESOURCE_MANAGER
#define MA_NO_GENERATION
#include "miniaudio.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <functional>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#ifdef _WIN32
#define API extern "C" __declspec(dllexport)
#else
#define API extern "C" __attribute__((visibility("default")))
#endif

#ifndef _WIN32
#define _fseeki64 fseeko  // off_t es de 64 bits en Mac y Linux
#endif

static const double PI = 3.14159265358979323846;
static const int FILE_RATE = 44100;  // así se guardan todas las pistas
using std::atomic;

static double nowSec() {
    using namespace std::chrono;
    return duration<double>(steady_clock::now().time_since_epoch()).count();
}
static inline float clampf(float v, float a, float b) { return v < a ? a : v > b ? b : v; }

static FILE* openUtf8(const char* path, const wchar_t* mode) {
#ifdef _WIN32
    wchar_t w[2048];
    if (!MultiByteToWideChar(CP_UTF8, 0, path, -1, w, 2048)) return nullptr;
    return _wfsopen(w, mode, 0x40 /* _SH_DENYNO: la otra parte sigue escribiendo */);
#else
    (void)mode;
    return fopen(path, "rb");
#endif
}
static ma_result decoderOpen(const char* path, ma_decoder* d) {
    ma_decoder_config c = ma_decoder_config_init(ma_format_s16, 2, FILE_RATE);
#ifdef _WIN32
    wchar_t w[2048];
    if (!MultiByteToWideChar(CP_UTF8, 0, path, -1, w, 2048)) return MA_INVALID_ARGS;
    return ma_decoder_init_file_w(w, &c, d);
#else
    return ma_decoder_init_file(path, &c, d);
#endif
}

// ------------------------------------------------------------------ cambio de frecuencia 44,1 -> 48 kHz
// Filtro polifásico (sinc con ventana de Kaiser). Se usa al cargar, no en vivo: la calidad es la de estudio.
struct Resampler {
    static const int TAPS = 48;
    int L = 1, M = 1;
    std::vector<float> h;
    void setup(int from, int to) {
        int a = from, b = to;
        while (b) { int t = a % b; a = b; b = t; }
        L = to / a;
        M = from / a;
        if (L == M) return;
        h.resize((size_t)L * TAPS);
        double cut = std::min(1.0, (double)to / from) * 0.97, beta = 10.0;
        auto i0 = [](double x) { double s = 1, t = 1; for (int k = 1; k < 40; k++) { t *= (x / 2 / k) * (x / 2 / k); s += t; } return s; };
        for (int p = 0; p < L; p++) {
            double sum = 0;
            for (int k = 0; k < TAPS; k++) {
                double x = (k - TAPS / 2 + 1) - (double)p / L;
                double u = x / (TAPS / 2);
                double w = std::abs(u) <= 1 ? i0(beta * std::sqrt(1 - u * u)) / i0(beta) : 0;
                double s = std::abs(x) < 1e-9 ? cut : std::sin(PI * x * cut) / (PI * x);
                h[(size_t)p * TAPS + k] = (float)(s * w);
                sum += s * w;
            }
            for (int k = 0; k < TAPS; k++) h[(size_t)p * TAPS + k] /= (float)sum;
        }
    }
    int64_t outLen(int64_t in) const { return L == M ? in : in * L / M; }
    int64_t inNeeded(int64_t out) const { return L == M ? out : out * M / L; }
    // src: estéreo intercalado con srcLen cuadros en total; escribe los cuadros [o0, o1) de la salida
    void run(const int16_t* src, int64_t srcLen, int16_t* dst, int64_t o0, int64_t o1) const {
        if (L == M) {
            memcpy(dst + o0 * 2, src + o0 * 2, (size_t)(o1 - o0) * 4);
            return;
        }
        for (int64_t o = o0; o < o1; o++) {
            int64_t t = o * M;
            int64_t base = t / L - TAPS / 2 + 1;
            const float* c = &h[(size_t)(t % L) * TAPS];
            float l = 0, r = 0;
            if (base >= 0 && base + TAPS <= srcLen) {
                const int16_t* s = src + base * 2;
                for (int k = 0; k < TAPS; k++) { l += s[2 * k] * c[k]; r += s[2 * k + 1] * c[k]; }
            } else {
                for (int k = 0; k < TAPS; k++) {
                    int64_t i = base + k;
                    if (i < 0 || i >= srcLen) continue;
                    l += src[2 * i] * c[k];
                    r += src[2 * i + 1] * c[k];
                }
            }
            dst[2 * o] = (int16_t)lrintf(clampf(l, -32768.f, 32767.f));
            dst[2 * o + 1] = (int16_t)lrintf(clampf(r, -32768.f, 32767.f));
        }
    }
};

// ------------------------------------------------------------------ filtros
struct Biquad {
    float b0 = 1, b1 = 0, b2 = 0, a1 = 0, a2 = 0, z1 = 0, z2 = 0;
    inline float run(float x) {
        float y = b0 * x + z1;
        z1 = b1 * x - a1 * y + z2;
        z2 = b2 * x - a2 * y;
        return y;
    }
    void highpass(double sr, double f, double q) {
        double w = 2 * PI * f / sr, c = std::cos(w), al = std::sin(w) / (2 * q), a0 = 1 + al;
        b0 = (float)((1 + c) / 2 / a0); b1 = (float)(-(1 + c) / a0); b2 = b0;
        a1 = (float)(-2 * c / a0); a2 = (float)((1 - al) / a0);
    }
    void bandpass(double sr, double f, double q) {
        double w = 2 * PI * f / sr, c = std::cos(w), al = std::sin(w) / (2 * q), a0 = 1 + al;
        b0 = (float)(al / a0); b1 = 0; b2 = -b0;
        a1 = (float)(-2 * c / a0); a2 = (float)((1 - al) / a0);
    }
    void peaking(double sr, double f, double q, double db) {
        double A = std::pow(10, db / 40), w = 2 * PI * f / sr, c = std::cos(w), al = std::sin(w) / (2 * q), a0 = 1 + al / A;
        b0 = (float)((1 + al * A) / a0); b1 = (float)(-2 * c / a0); b2 = (float)((1 - al * A) / a0);
        a1 = b1; a2 = (float)((1 - al / A) / a0);
    }
};

struct Limiter {  // compresor con techo, estéreo enlazado
    float env = 0, att = 0, rel = 0, thr = 0.35f, ratio = 14;
    void setup(double sr, float t, float r, double a, double rl) {
        thr = t; ratio = r;
        att = (float)(1 - std::exp(-1 / (a * sr)));
        rel = (float)(1 - std::exp(-1 / (rl * sr)));
    }
    inline float gain(float peak) {
        env += (peak > env ? att : rel) * (peak - env);
        return env <= thr ? 1.f : std::pow(env / thr, 1.f / ratio - 1.f);
    }
};

struct Reverb {  // sala (8 peines con amortiguación + 4 pasa-todo por canal)
    struct Comb { std::vector<float> b; size_t i = 0; float lp = 0; };
    struct Ap { std::vector<float> b; size_t i = 0; };
    Comb c[2][8];
    Ap a[2][4];
    float fb = 0.84f, damp = 0.28f;
    std::vector<float> pre;
    size_t pi = 0;
    void setup(double sr) {
        static const int C[8] = {1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617}, A[4] = {556, 441, 341, 225};
        for (int ch = 0; ch < 2; ch++) {
            for (int k = 0; k < 8; k++) { c[ch][k].b.assign((size_t)((C[k] + ch * 23) * sr / 44100), 0); c[ch][k].i = 0; }
            for (int k = 0; k < 4; k++) { a[ch][k].b.assign((size_t)((A[k] + ch * 23) * sr / 44100), 0); a[ch][k].i = 0; }
        }
        pre.assign((size_t)(0.018 * sr), 0);
    }
    inline void run(float in, float& l, float& r) {
        float x = pre[pi];
        pre[pi] = in;
        if (++pi >= pre.size()) pi = 0;
        x *= 0.03f;
        float o[2];
        for (int ch = 0; ch < 2; ch++) {
            float s = 0;
            for (auto& k : c[ch]) {
                float y = k.b[k.i];
                k.lp = y * (1 - damp) + k.lp * damp + 1e-20f;
                k.b[k.i] = x + k.lp * fb;
                if (++k.i >= k.b.size()) k.i = 0;
                s += y;
            }
            for (auto& k : a[ch]) {
                float y = k.b[k.i];
                k.b[k.i] = s + y * 0.5f;
                s = y - s;
                if (++k.i >= k.b.size()) k.i = 0;
            }
            o[ch] = s;
        }
        l = o[0];
        r = o[1];
    }
};

// ------------------------------------------------------------------ voz: filtro de ruido + afinador
// Es el mismo algoritmo que tenía la versión web (probado cantando), ahora en el hilo de audio nativo.
static float pcDelta(float from, float to) {
    float d = std::fmod(to - from, 12.f);
    if (d > 6) d -= 12;
    if (d < -6) d += 12;
    return d;
}
struct VoiceFx {
    static const int DEC = 4, WIN = 512, HOP = 256, LINE = 4096;
    double sr = 48000;
    float env = 0, g = 1, aEnv, rEnv, aG, rG;
    int hold = 0, holdN;
    float lp = 0, acc = 0;
    int accN = 0, decW = 0, since = 0;
    float dec[WIN * 2] = {}, nsdf[WIN] = {}, line[LINE] = {};
    float midi = -1, phase = 0, ratio = 1, active = 0;
    int w = 0, W;
    Biquad hp;
    void setup(double s) {
        sr = s;
        aEnv = (float)(1 - std::exp(-1 / (0.002 * sr))); rEnv = (float)(1 - std::exp(-1 / (0.09 * sr)));
        aG = (float)(1 - std::exp(-1 / (0.004 * sr))); rG = (float)(1 - std::exp(-1 / (0.12 * sr)));
        holdN = (int)(0.15 * sr);
        W = (int)(0.028 * sr);
        hp.highpass(sr, 95, 0.6);
    }
    void run(float* x, int n, float gate, int tune, float ref, unsigned scale) {
        float thr = gate > 0 ? std::pow(10.f, (-62 + gate * 34) / 20) : 0;
        bool tuning = tune > 0;
        for (int i = 0; i < n; i++) {
            float s = hp.run(x[i]), a = std::abs(s);
            env += (a > env ? aEnv : rEnv) * (a - env);
            float tg = 1;
            if (thr > 0) {
                if (env >= thr) hold = holdN;
                else if (hold > 0) hold--;
                else { float r = std::max(0.f, (env / thr - 0.5f) * 2); tg = std::max(0.02f, r * r); }
            }
            g += (tg > g ? aG : rG) * (tg - g);
            s *= g;
            if (tuning || active > 0) {
                if (tuning) feed(s);
                line[w] = s;
                float y = shift();
                w = (w + 1) & (LINE - 1);
                active += ((tuning ? 1.f : 0.f) - active) * 0.0005f;
                if (!tuning && active < 0.001f) active = 0;
                s += (y - s) * active;
            }
            x[i] = s;
        }
        if (tuning) retune(tune, ref, scale, n);
    }
    void feed(float s) {
        lp += 0.35f * (s - lp);
        acc += lp;
        if (++accN == DEC) {
            float v = acc / DEC;
            acc = 0; accN = 0;
            dec[decW] = dec[decW + WIN] = v;
            decW = (decW + 1) % WIN;
        }
        if (++since >= HOP) { since = 0; midi = detect(); }
    }
    float detect() {
        const float* b = dec + decW;
        double fs = sr / DEC;
        int lo = std::max(2, (int)(fs / 900)), hi = std::min((int)(fs / 75), WIN / 2), n = WIN - hi;
        float e0 = 0;
        for (int i = 0; i < n; i++) e0 += b[i] * b[i];
        if (e0 / n < 1e-6f) return -1;
        float mx = 0;
        for (int lag = lo; lag <= hi; lag++) {
            float ac = 0, e = 0;
            for (int i = 0; i < n; i++) { float p = b[i], q = b[i + lag]; ac += p * q; e += p * p + q * q; }
            nsdf[lag] = e > 0 ? 2 * ac / e : 0;
            mx = std::max(mx, nsdf[lag]);
        }
        if (mx < 0.75f) return -1;
        for (int lag = lo + 1; lag < hi; lag++) {
            float v = nsdf[lag];
            if (v > 0.9f * mx && v >= nsdf[lag - 1] && v >= nsdf[lag + 1]) {
                float a = nsdf[lag - 1], c = nsdf[lag + 1], d = 2 * (a - 2 * v + c);
                float sh = std::abs(d) > 1e-9f ? (a - c) / d : 0;
                return (float)(69 + 12 * std::log2(fs / (lag + sh) / 440));
            }
        }
        return -1;
    }
    static float target(float m, float ref, unsigned scale) {
        if (ref > 0) { float d = pcDelta(m, ref); if (std::abs(d) <= 1.6f) return m + d; }
        float r = std::round(m), best = r, bd = 99;
        if (!scale) return r;
        for (int k = -2; k <= 2; k++) {
            int n = (int)r + k;
            if (!(scale >> (((n % 12) + 12) % 12) & 1)) continue;
            if (std::abs(n - m) < bd) { bd = std::abs(n - m); best = (float)n; }
        }
        return best;
    }
    void retune(int tune, float ref, unsigned scale, int n) {
        float amount = tune == 1 ? 0.75f : 1.f, speed = tune == 1 ? 0.06f : 0.008f, want = 1;
        if (midi > 0) want = std::pow(2.f, clampf((target(midi, ref, scale) - midi) * amount, -2, 2) / 12);
        float k = 1 - std::exp(-(float)(n / sr) / speed);
        ratio += (want - ratio) * (midi < 0 ? k * 0.3f : k);
    }
    float shift() {
        phase += (1 - ratio) / W;
        phase -= std::floor(phase);
        if (std::abs(ratio - 1) < 0.002f) phase += (std::round(phase * 2) / 2 - phase) * 0.0008f;
        float p2 = phase + 0.5f;
        if (p2 >= 1) p2 -= 1;
        float w1 = 0.5f - 0.5f * std::cos((float)(2 * PI) * phase);
        return rd(16 + phase * W) * w1 + rd(16 + p2 * W) * (1 - w1);
    }
    float rd(float delay) {
        float pos = w - delay;
        int i = (int)std::floor(pos);
        float f = pos - i, a = line[i & (LINE - 1)], b = line[(i + 1) & (LINE - 1)];
        return a + (b - a) * f;
    }
};

// Autocorrelación normalizada (McLeod): nota MIDI o -1, y nivel
static float detectPitch(const float* in, int n0, double sr, float& rms) {
    static thread_local float work[2048], nsdf[1024];
    float e = 0;
    for (int i = 0; i < n0; i++) e += in[i] * in[i];
    rms = std::sqrt(e / n0);
    if (rms < 0.012f) return -1;
    int dec = sr > 30000 ? 2 : 1, n = n0 / dec;
    for (int i = 0; i < n; i++) work[i] = dec == 2 ? (in[2 * i] + in[2 * i + 1]) * 0.5f : in[i];
    double fs = sr / dec;
    int lo = (int)(fs / 1000), hi = std::min((int)(fs / 70), n / 2), W = n - hi;
    float mx = 0;
    for (int lag = lo; lag <= hi; lag++) {
        float ac = 0, en = 0;
        for (int i = 0; i < W; i++) { float a = work[i], b = work[i + lag]; ac += a * b; en += a * a + b * b; }
        nsdf[lag] = en > 0 ? 2 * ac / en : 0;
        mx = std::max(mx, nsdf[lag]);
    }
    if (mx < 0.6f) return -1;
    for (int lag = lo + 1; lag < hi; lag++) {
        float v = nsdf[lag];
        if (v > 0.9f * mx && v >= nsdf[lag - 1] && v >= nsdf[lag + 1]) {
            float a = nsdf[lag - 1], c = nsdf[lag + 1], d = 2 * (a - 2 * v + c);
            float sh = std::abs(d) > 1e-9f ? (a - c) / d : 0;
            return (float)(69 + 12 * std::log2(fs / (lag + sh) / 440));
        }
    }
    return -1;
}

// ------------------------------------------------------------------ una voz (micrófono o celular)
struct Voice {
    static const unsigned N = 1u << 16;  // cola entre quien graba y quien reproduce
    std::vector<float> ring = std::vector<float>(N, 0.f);
    atomic<uint64_t> wr{0};
    double rd = 0;
    bool primed = false;
    atomic<int> srcRate{48000};
    atomic<float> target{0.012f};  // segundos de colchón: se ajusta solo
    float minTarget = 0.008f;
    atomic<float> gain{1.f}, midi{-1.f}, level{0.f};
    atomic<bool> live{false};
    atomic<int> underruns{0};
    float curGain = 1, avgFill = 0;
    int calm = 0;
    VoiceFx fx;
    int ch = 0;          // 0 = mezcla, 1 = izquierdo, 2 = derecho
    int device = -1;     // micrófono de la PC del que sale (-1 = celular)

    void push(float v, uint64_t i) { ring[i & (N - 1)] = v; }
    // lee n muestras a la frecuencia de salida, acompañando el reloj de la otra placa
    void pull(float* out, int n, double outRate) {
        uint64_t w = wr.load(std::memory_order_acquire);
        double sr = srcRate.load(), want = target.load() * sr, fill = (double)w - rd;
        double block = n * sr / outRate;
        if (!primed || fill > N / 2) {
            if ((double)w < want + block + 4) { memset(out, 0, n * 4); return; }
            rd = (double)w - want - block;
            primed = true;
            avgFill = (float)(want + block);
            fill = want + block;
        }
        avgFill += 0.02f * ((float)fill - avgFill);
        double err = (avgFill - block - want) / sr;  // segundos de más
        if (err > 0.06) { rd = (double)w - want - block; avgFill = (float)(want + block); err = 0; }  // quedó muy atrás
        double step = sr / outRate * (1 + std::max(-0.004, std::min(0.02, err * 0.6)));
        if (rd + step * n + 3 > (double)w) {  // se quedó sin sonido: más colchón
            for (int i = 0; i < n; i++) out[i] = rd + 3 < (double)w ? read(step) : 0.f;
            underruns++;
            target.store(std::min(0.12f, target.load() + 0.003f));
            primed = false;
            calm = 0;
            return;
        }
        for (int i = 0; i < n; i++) out[i] = read(step);
        if (++calm > 500) { calm = 0; target.store(std::max(minTarget, target.load() - 0.001f)); }
    }
    inline float read(double step) {
        uint64_t i = (uint64_t)rd;
        float f = (float)(rd - (double)i);
        float a = ring[(i - 1) & (N - 1)], b = ring[i & (N - 1)], c = ring[(i + 1) & (N - 1)], d = ring[(i + 2) & (N - 1)];
        rd += step;
        float m0 = (c - a) * 0.5f, m1 = (d - b) * 0.5f, t2 = f * f, t3 = t2 * f;
        return (2 * t3 - 3 * t2 + 1) * b + (t3 - 2 * t2 + f) * m0 + (-2 * t3 + 3 * t2) * c + (t3 - t2) * m1;
    }
};

struct Capture {
    ma_device dev{};
    std::string id;
    int refs = 0, channels = 1;
    bool ok = false;
};

// ------------------------------------------------------------------ pistas
struct Track {
    int knob = 0;
    std::vector<int16_t> pcm;  // estéreo a la frecuencia de salida (reservado entero de entrada)
};
struct Bank {
    std::vector<std::unique_ptr<Track>> tracks;
    int64_t total = 0;          // cuadros del tema entero
    atomic<int64_t> avail{0};   // cuadros listos
    atomic<bool> cancel{false}, failed{false}, ready{false};
    atomic<float> progress{0};
    std::thread th;
    std::string error;
};
struct Clip { std::vector<float> l, r; int64_t pos = 0; float gain = 0, want = 1; int64_t fadeOut = 0; };

struct Synth {  // un sonido de menú
    bool on = false, noise = false;
    int type = 0;
    double t = 0, dur = 0, at = 0, freq = 0, ph = 0, slide = 0, att = 0;
    float gain = 0;
    Biquad bp;
    uint32_t seed = 1;
    int n = 0;
};

enum { GUIDE, BACKING, DRUMS, BASS, OTHER, KNOBS };
static const int MAXV = 12, NOTCH = 8, BANDS = 24;

struct Engine {
    ma_context ctx{};
    bool ctxOk = false;
    ma_device out{};
    atomic<bool> outOk{false}, lost{false};
    std::string outId;
    double sr = 48000;
    atomic<double> latency{0.03};
    atomic<float> extraDelay{0};

    atomic<Bank*> bank{nullptr}, next{nullptr};
    std::vector<std::pair<double, std::function<void()>>> trash;
    Resampler rs;

    atomic<bool> playing{false}, ended{false}, waiting{false};
    atomic<int64_t> pos{0}, seekTo{-1}, cbPos{0};
    atomic<double> cbTime{0};
    float trans = 0;  // fundido de pausa/arranque
    atomic<float> knob[KNOBS], master{1};
    float cur[KNOBS] = {1, 1, 1, 1, 1}, curMaster = 1;
    atomic<float> bankFade{1};
    atomic<Bank*> old{nullptr};  // la que sonaba antes del cambio (la libera el hilo de la app)

    Voice* voices[MAXV] = {};
    atomic<bool> vOn[MAXV];
    Capture* caps[MAXV] = {};
    atomic<float> gate{0.35f}, ref{-1}, monitor{0}, wet{0.3f}, duck{1};
    atomic<int> tune{0};
    atomic<unsigned> scale{0};
    float curMon = 0, curWet = 0;
    Biquad notch[NOTCH];
    struct NotchCtl { atomic<float> freq{0}, depth{0}; atomic<int> ver{0}; int seen = 0; float at = 0; } nc[NOTCH];
    Limiter vlim, mlim;
    Reverb rev;
    std::vector<float> vbuf, bus;

    static const int FFTN = 4096;
    float busHist[FFTN] = {}, outHist[FFTN] = {};
    atomic<uint32_t> histW{0};
    atomic<float> energy{0};
    atomic<float> bands[BANDS];
    atomic<int> howls{0};
    atomic<float> howlFreq{0};
    atomic<bool> guardOn{true};

    atomic<Clip*> clip{nullptr};
    atomic<int> clipToken{0};
    atomic<float> clipVol{0.5f};

    Synth syn[48];
    ma_spinlock synLock = 0;
    atomic<float> sfxVol{0.3f};

    std::thread analysis;
    atomic<bool> quit{false};
    std::mutex apiLock;
};
static Engine* E = nullptr;

static void later(std::function<void()> f) { E->trash.push_back({nowSec() + 1.0, std::move(f)}); }
static void sweep(bool all = false) {
    auto& t = E->trash;
    for (size_t i = 0; i < t.size();)
        if (all || t[i].first < nowSec()) { t[i].second(); t.erase(t.begin() + i); }
        else i++;
}
static void freeBank(Bank* b) {
    if (!b) return;
    b->cancel = true;
    later([b] { if (b->th.joinable()) b->th.join(); delete b; });
}

// ------------------------------------------------------------------ hilo de audio
static void mixBank(Engine& e, Bank* b, int64_t pos, float* out, int n, float g0, float g1) {
    if (!b) return;
    int64_t can = std::min<int64_t>(n, std::max<int64_t>(0, b->avail.load(std::memory_order_acquire) - pos));
    const float k = 1.f / 32768.f;
    for (auto& t : b->tracks) {
        float a = e.cur[t->knob], z = a + (e.knob[t->knob].load() - a) * std::min(1.f, n / (0.03f * (float)e.sr));
        float s0 = a * g0 * k, ds = (z * g1 * k - s0) / n;
        if (a < 1e-4f && z < 1e-4f) continue;
        const int16_t* p = t->pcm.data() + pos * 2;
        for (int64_t i = 0; i < can; i++) {
            float g = s0 + ds * i;
            out[2 * i] += p[2 * i] * g;
            out[2 * i + 1] += p[2 * i + 1] * g;
        }
    }
}

static void render(Engine& e, float* out, int n) {
    memset(out, 0, (size_t)n * 8);
    // ---- música
    if (!e.old.load()) if (Bank* nb = e.next.exchange(nullptr)) {  // llegaron las pistas definitivas: fundido corto
        e.bankFade = 0;
        e.old = e.bank.exchange(nb);
    }
    Bank* b = e.bank.load();
    int64_t sk = e.seekTo.exchange(-1);
    if (sk >= 0) { e.pos = sk; e.trans = 0; e.ended = false; }
    int64_t pos = e.pos.load();
    bool play = e.playing.load() && b;
    if (play && pos >= b->avail.load() && pos < b->total) { e.waiting = true; play = false; e.trans = 0; }
    else e.waiting = false;
    float tw = play ? 1.f : 0.f, t0 = e.trans;
    float dt = n / (float)(0.012 * e.sr);
    float t1 = tw > t0 ? std::min(tw, t0 + dt) : std::max(tw, t0 - dt);
    e.cbPos.store(pos);
    e.cbTime.store(nowSec());
    if (b && (t0 > 0 || t1 > 0)) {
        float f0 = e.bankFade, f1 = std::min(1.f, f0 + n / (float)(0.04 * e.sr));
        mixBank(e, b, pos, out, n, t0 * f0, t1 * f1);
        if (Bank* o = e.old.load(); o && f0 < 1) mixBank(e, o, pos, out, n, t0 * (1 - f0), t1 * (1 - f1));
        e.bankFade = f1;
        pos += n;
        if (pos >= b->total) { pos = b->total; if (e.playing) { e.playing = false; e.ended = true; } }
        e.pos = pos;
    }
    e.trans = t1;
    for (int k = 0; k < KNOBS; k++) e.cur[k] += (e.knob[k].load() - e.cur[k]) * std::min(1.f, n / (0.03f * (float)e.sr));
    float m0 = e.curMaster;
    e.curMaster += (e.master.load() - e.curMaster) * std::min(1.f, n / (0.03f * (float)e.sr));
    float en = 0;
    for (int i = 0; i < n; i++) {
        float g = m0 + (e.curMaster - m0) * i / n;
        out[2 * i] *= g;
        out[2 * i + 1] *= g;
        en += out[2 * i] * out[2 * i];
    }

    // ---- avance del tema
    if (Clip* c = e.clip.load()) {
        int64_t len = (int64_t)c->l.size();
        float up = 1.f / (float)(0.5 * e.sr), down = 1.f / (float)(0.25 * e.sr), v = e.clipVol.load();
        for (int i = 0; i < n && c->pos < len; i++, c->pos++) {
            float want = (c->pos > len - (int64_t)(1.5 * e.sr)) ? 0.f : c->want;
            c->gain += want > c->gain ? std::min(up, want - c->gain) : -std::min(down, c->gain - want);
            float g = c->gain * v;
            out[2 * i] += c->l[c->pos] * g;
            out[2 * i + 1] += c->r[c->pos] * g;
            en += c->l[c->pos] * c->l[c->pos] * g * g;
        }
    }
    float rms = std::sqrt(en / n);
    e.energy.store(e.energy.load() + (std::min(1.f, rms * 3) - e.energy.load()) * std::min(1.f, n / (0.1f * (float)e.sr)));

    // ---- voces
    e.vbuf.resize(std::max<size_t>(e.vbuf.size(), n));
    e.bus.resize(std::max<size_t>(e.bus.size(), n));
    float* v = e.vbuf.data();
    float* bus = e.bus.data();
    memset(bus, 0, n * 4);
    int tune = e.tune.load();
    float gate = e.gate.load(), ref = e.ref.load();
    unsigned sc = e.scale.load();
    for (int k = 0; k < MAXV; k++) {
        if (!e.vOn[k].load(std::memory_order_acquire)) continue;
        Voice& vo = *e.voices[k];
        vo.pull(v, n, e.sr);
        vo.fx.run(v, n, gate, tune, ref, sc);
        float g0 = vo.curGain;
        vo.curGain += (vo.gain.load() - vo.curGain) * std::min(1.f, n / (0.05f * (float)e.sr));
        for (int i = 0; i < n; i++) bus[i] += v[i] * (g0 + (vo.curGain - g0) * i / n);
    }
    for (int k = 0; k < NOTCH; k++) {
        auto& c = e.nc[k];
        int ver = c.ver.load(std::memory_order_acquire);
        if (ver != c.seen) { c.seen = ver; e.notch[k].peaking(e.sr, std::max(50.f, c.freq.load()), 30, c.depth.load()); }
        if (c.freq.load() > 0) for (int i = 0; i < n; i++) bus[i] = e.notch[k].run(bus[i]);
    }
    float mw = e.monitor.load() * e.duck.load(), ww = e.wet.load() * 2.4f;
    float kM = 1 - std::exp(-1 / (0.02f * (float)e.sr));
    uint32_t hw = e.histW.load();
    for (int i = 0; i < n; i++) {
        float x = bus[i] * e.vlim.gain(std::abs(bus[i]));
        e.busHist[(hw + i) & (Engine::FFTN - 1)] = x;
        e.curMon += (mw - e.curMon) * kM;
        e.curWet += (ww - e.curWet) * kM;
        x *= e.curMon;
        float l, r;
        e.rev.run(x, l, r);
        out[2 * i] += x + l * e.curWet;
        out[2 * i + 1] += x + r * e.curWet;
    }

    // ---- sonidos de menú
    if (float sv = e.sfxVol.load(); sv > 0) {
        ma_spinlock_lock(&e.synLock);
        for (auto& s : e.syn) {
            if (!s.on) continue;
            for (int i = 0; i < n; i++) {
                double t = s.t - s.at;
                s.t += 1 / e.sr;
                if (t < 0) continue;
                if (t >= s.dur) { s.on = false; break; }
                float a, env;
                if (s.noise) {
                    s.seed = s.seed * 1664525u + 1013904223u;
                    if (s.slide > 0 && (s.n++ & 31) == 0) s.bp.bandpass(e.sr, s.freq * std::pow(s.slide, t / s.dur), s.att);
                    a = s.bp.run((float)(int32_t)s.seed / 2147483648.f);
                    env = s.gain * std::pow(0.0001f / s.gain, (float)(t / s.dur));
                } else {
                    double f = s.slide > 0 ? s.freq * std::pow(s.slide, t / s.dur) : s.freq;
                    s.ph += f / e.sr;
                    s.ph -= std::floor(s.ph);
                    float p = (float)s.ph;
                    a = s.type == 0 ? std::sin((float)(2 * PI) * p) : s.type == 1 ? 4 * std::abs(p - 0.5f) - 1 : (p < 0.5f ? 1.f : -1.f);
                    env = t < s.att ? s.gain * (float)(t / s.att)
                                    : s.gain * std::pow(0.0001f / s.gain, (float)((t - s.att) / (s.dur - s.att)));
                }
                a *= env * sv;
                out[2 * i] += a;
                out[2 * i + 1] += a;
            }
        }
        ma_spinlock_unlock(&e.synLock);
    }

    // ---- salida
    for (int i = 0; i < n; i++) {
        float g = e.mlim.gain(std::max(std::abs(out[2 * i]), std::abs(out[2 * i + 1])));
        out[2 * i] = clampf(out[2 * i] * g, -1, 1);
        out[2 * i + 1] = clampf(out[2 * i + 1] * g, -1, 1);
        e.outHist[(hw + i) & (Engine::FFTN - 1)] = out[2 * i] + out[2 * i + 1];
    }
    e.histW.store(hw + n);
}

static void onOutput(ma_device* d, void* out, const void*, ma_uint32 n) {
    (void)d;
    float* o = (float*)out;
    while (n) {  // en bloques chicos: las perillas se mueven suaves
        int k = (int)std::min<ma_uint32>(n, 256);
        render(*E, o, k);
        o += k * 2;
        n -= k;
    }
}
static void onNotify(const ma_device_notification* p) {
    if (p->type == ma_device_notification_type_stopped && E && !E->quit && p->pDevice == &E->out && E->outOk) E->lost = true;
}
static void onCapture(ma_device* d, void*, const void* in, ma_uint32 n) {
    int idx = (int)(intptr_t)d->pUserData;
    const float* x = (const float*)in;
    int ch = (int)d->capture.channels;
    for (int k = 0; k < MAXV; k++) {
        if (!E->vOn[k].load(std::memory_order_acquire)) continue;
        Voice& v = *E->voices[k];
        if (v.device != idx) continue;
        uint64_t w = v.wr.load();
        for (ma_uint32 i = 0; i < n; i++) {
            float s = ch < 2 ? x[i] : v.ch == 1 ? x[ch * i] : v.ch == 2 ? x[ch * i + 1] : 0.5f * (x[ch * i] + x[ch * i + 1]);
            v.push(s, w + i);
        }
        v.wr.store(w + n, std::memory_order_release);
    }
}

// ------------------------------------------------------------------ análisis
static void fft(std::vector<float>& re, std::vector<float>& im) {
    int n = (int)re.size();
    for (int i = 1, j = 0; i < n; i++) {
        int bit = n >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) { std::swap(re[i], re[j]); std::swap(im[i], im[j]); }
    }
    for (int len = 2; len <= n; len <<= 1) {
        double a = -2 * PI / len;
        float wr = (float)std::cos(a), wi = (float)std::sin(a);
        for (int i = 0; i < n; i += len) {
            float cr = 1, ci = 0;
            for (int k = 0; k < len / 2; k++) {
                int p = i + k, q = p + len / 2;
                float tr = re[q] * cr - im[q] * ci, ti = re[q] * ci + im[q] * cr;
                re[q] = re[p] - tr; im[q] = im[p] - ti;
                re[p] += tr; im[p] += ti;
                float nr = cr * wr - ci * wi;
                ci = cr * wi + ci * wr;
                cr = nr;
            }
        }
    }
}

// Un acople es un tono puro que se sostiene y crece. Un pico angosto, muy por encima de lo que lo rodea, quieto y sin
// la serie de armónicos de una voz -> se le pone un filtro finito justo ahí y se baja el retorno un momento.
struct Guard {
    struct H { int bin, n; float v; bool grow, seen; };
    std::vector<H> hist;
    double duckAt = -9, duckEnd = 0;
    void notchAt(Engine& e, float f) {
        double t = nowSec();
        Engine::NotchCtl* n = nullptr;
        for (auto& c : e.nc) if (c.freq > 0 && std::abs(c.freq - f) / f < 0.03f) n = &c;
        if (n && n->depth <= -30) { n->at = (float)t; return; }  // al máximo y sigue: es un tono de verdad
        if (n) n->depth = std::max(-30.f, n->depth - 6);
        else {
            for (auto& c : e.nc) if (c.freq <= 0) { n = &c; break; }
            if (!n) { n = &e.nc[0]; for (auto& c : e.nc) if (c.at < n->at) n = &c; }
            n->depth = -18;
            n->freq = f;
        }
        n->at = (float)t;
        n->ver++;
        e.howls++;
        e.howlFreq = f;
        if (t - duckAt < 3) return;
        duckAt = t;
        duckEnd = t + 1;
        e.duck = 0.35f;
    }
    void step(Engine& e, const std::vector<float>& db) {
        if (duckEnd && nowSec() > duckEnd) { duckEnd = 0; e.duck = 1; }
        double hz = e.sr / Engine::FFTN;
        int lo = (int)std::ceil(150 / hz), hi = std::min((int)db.size() - 25, (int)(7000 / hz));
        struct P { int i; float v, pa; };
        std::vector<P> ps;
        for (int i = lo; i < hi; i++) {
            float v = db[i];
            if (v < -48 || v < db[i - 1] || v < db[i + 1]) continue;
            float s = 0;
            for (int k = 6; k <= 24; k++) s += db[i - k] + db[i + k];
            if (v - s / 38 < 22) continue;
            ps.push_back({i, v, v - s / 38});
        }
        std::sort(ps.begin(), ps.end(), [](const P& a, const P& b) { return a.v > b.v; });
        if (ps.size() > 3) ps.resize(3);
        for (auto& h : hist) h.seen = false;
        for (auto& p : ps) {
            bool sub = false;
            for (int d = 2; d <= 3; d++) {
                int j = (int)std::round(p.i / (double)d);
                if (j > lo && std::max({db[j - 1], db[j], db[j + 1]}) > p.v - 15) sub = true;
            }
            if (sub) continue;
            H* h = nullptr;
            for (auto& x : hist) if (std::abs(x.bin - p.i) <= 1) h = &x;
            if (!h) { hist.push_back({p.i, 0, p.v, true, true}); h = &hist.back(); }
            h->n++;
            h->grow = p.v >= h->v - 1.5f;
            h->v = p.v;
            h->bin = p.i;
            h->seen = true;
            if ((h->n >= 8 && h->grow) || (h->n >= 4 && p.pa > 34)) { notchAt(e, (float)(p.i * hz)); h->seen = false; }
        }
        hist.erase(std::remove_if(hist.begin(), hist.end(), [](const H& h) { return !h.seen; }), hist.end());
    }
};

static void analyze(Engine& e, Guard& g, int tick) {
    static thread_local float buf[2048];
    for (int k = 0; k < MAXV; k++) {
        if (!e.vOn[k].load(std::memory_order_acquire)) continue;
        Voice& v = *e.voices[k];
        uint64_t w = v.wr.load(std::memory_order_acquire);
        if (w < 2048) { v.midi = -1; v.level = 0; continue; }
        for (int i = 0; i < 2048; i++) buf[i] = v.ring[(w - 2048 + i) & (Voice::N - 1)];
        float rms;
        v.midi = detectPitch(buf, 2048, v.srcRate.load(), rms);
        v.level = rms;
    }
    if (tick % 3) return;
    const int N = Engine::FFTN;
    static std::vector<float> win;
    if (win.empty()) for (int i = 0; i < N; i++) win.push_back((float)(0.42 - 0.5 * std::cos(2 * PI * i / N) + 0.08 * std::cos(4 * PI * i / N)));
    uint32_t hw = e.histW.load();
    auto spectrum = [&](const float* h) {
        std::vector<float> re(N), im(N, 0.f), db(N / 2);
        for (int i = 0; i < N; i++) re[i] = h[(hw + i) & (N - 1)] * win[i];
        fft(re, im);
        for (int i = 0; i < N / 2; i++) db[i] = 20 * std::log10(std::sqrt(re[i] * re[i] + im[i] * im[i]) / N + 1e-9f);
        return db;
    };
    if (e.guardOn && e.monitor.load() > 0) g.step(e, spectrum(e.busHist));
    else if (e.duck < 1) e.duck = 1;
    auto db = spectrum(e.outHist);  // para que el fondo se mueva con la música
    for (int b = 0; b < BANDS; b++) {
        double f0 = 45 * std::pow(2.0, b * 8.0 / BANDS), f1 = 45 * std::pow(2.0, (b + 1) * 8.0 / BANDS);
        int i0 = std::max(1, (int)(f0 * N / e.sr)), i1 = std::max(i0 + 1, std::min(N / 2, (int)(f1 * N / e.sr)));
        float m = -120;
        for (int i = i0; i < i1; i++) m = std::max(m, db[i]);
        float x = clampf((m + 62 + b * 0.9f) / 42, 0, 1), c = e.bands[b];
        e.bands[b] = c + (x - c) * (x > c ? 0.65f : 0.22f);
    }
}

// ------------------------------------------------------------------ cargar pistas
static void loadBank(Bank* b, std::vector<std::string> paths) {
    size_t n = paths.size();
    std::vector<std::thread> ts;
    std::vector<int64_t> got(n, 0);
    std::vector<atomic<float>> prog(n);
    for (auto& p : prog) p = 0;
    atomic<bool> bad{false};
    for (size_t k = 0; k < n; k++)
        ts.emplace_back([&, k] {
            ma_decoder d;
            if (decoderOpen(paths[k].c_str(), &d) != MA_SUCCESS) { bad = true; return; }
            ma_uint64 len = 0;
            ma_decoder_get_length_in_pcm_frames(&d, &len);
            std::vector<int16_t> raw;
            raw.resize((size_t)(len ? len : 44100 * 600) * 2);
            ma_uint64 tot = 0;
            while (!b->cancel) {
                ma_uint64 want = std::min<ma_uint64>(65536, raw.size() / 2 - tot), r = 0;
                if (!want) break;
                ma_result e = ma_decoder_read_pcm_frames(&d, raw.data() + tot * 2, want, &r);
                tot += r;
                prog[k] = len ? (float)tot / len * 0.75f : 0.3f;
                if (!r || e != MA_SUCCESS) break;
            }
            ma_decoder_uninit(&d);
            int64_t o = E->rs.outLen((int64_t)tot);
            Track& t = *b->tracks[k];
            t.pcm.resize((size_t)o * 2);
            for (int64_t i = 0; i < o && !b->cancel; i += 1 << 18) E->rs.run(raw.data(), (int64_t)tot, t.pcm.data(), i, std::min(o, i + (1 << 18)));
            got[k] = o;
            prog[k] = 1;
        });
    atomic<bool> fin{false};
    std::thread mon([&] {
        while (!fin) {
            float s = 0;
            for (auto& p : prog) s += p;
            b->progress = s / n;
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
        }
    });
    for (auto& t : ts) t.join();
    fin = true;
    mon.join();
    if (bad || b->cancel) { b->failed = true; return; }
    int64_t mx = *std::max_element(got.begin(), got.end());
    for (auto& t : b->tracks) t->pcm.resize((size_t)mx * 2, 0);
    b->total = mx;
    b->avail.store(mx, std::memory_order_release);
    b->progress = 1;
    b->ready = true;
}

// Pistas que todavía se están separando: se lee lo que va apareciendo en los archivos PCM.
static void followBank(Bank* b, std::vector<std::string> paths, int64_t inTotal) {
    size_t n = paths.size();
    std::vector<std::vector<int16_t>> raw(n);
    std::vector<FILE*> f(n, nullptr);
    std::vector<int64_t> have(n, 0);
    for (auto& r : raw) r.assign((size_t)inTotal * 2, 0);
    int64_t done = 0;
    double idle = nowSec();
    while (!b->cancel) {
        bool moved = false;
        for (size_t k = 0; k < n; k++) {
            if (!f[k]) f[k] = openUtf8(paths[k].c_str(), L"rb");
            if (!f[k]) continue;
            clearerr(f[k]);
            _fseeki64(f[k], have[k] * 4, SEEK_SET);
            size_t r = fread(raw[k].data() + have[k] * 2, 4, (size_t)(inTotal - have[k]), f[k]);
            if (r) { have[k] += (int64_t)r; moved = true; }
        }
        int64_t in = *std::min_element(have.begin(), have.end());
        bool full = in >= inTotal;
        int64_t o = full ? b->total : std::max<int64_t>(0, E->rs.outLen(in - Resampler::TAPS) - 2);
        if (o > done) {
            for (size_t k = 0; k < n; k++) E->rs.run(raw[k].data(), in, b->tracks[k]->pcm.data(), done, o);
            done = o;
            b->avail.store(done, std::memory_order_release);
            b->progress = 1;
            b->ready = true;
        }
        if (full) break;
        if (moved) idle = nowSec();
        else if (nowSec() - idle > 90) { b->failed = true; break; }
        std::this_thread::sleep_for(std::chrono::milliseconds(60));
    }
    for (auto* x : f) if (x) fclose(x);
}

// ------------------------------------------------------------------ dispositivos
static std::string hexId(const ma_device_id& id) {
    static const char* H = "0123456789abcdef";
    const unsigned char* p = (const unsigned char*)&id;
    size_t n = sizeof(id);
    while (n && !p[n - 1]) n--;
    std::string s;
    for (size_t i = 0; i < n; i++) { s += H[p[i] >> 4]; s += H[p[i] & 15]; }
    return s;
}
static bool unhex(const std::string& s, ma_device_id& id) {
    memset(&id, 0, sizeof id);
    if (s.empty() || s.size() / 2 > sizeof id) return false;
    unsigned char* p = (unsigned char*)&id;
    for (size_t i = 0; i + 1 < s.size(); i += 2) p[i / 2] = (unsigned char)strtol(s.substr(i, 2).c_str(), nullptr, 16);
    return true;
}
static std::string esc(const char* s) {
    std::string o;
    for (; *s; s++) { if (*s == '"' || *s == '\\') o += '\\'; if ((unsigned char)*s >= 32) o += *s; }
    return o;
}

static void setupRate(double sr) {
    Engine& e = *E;
    e.sr = sr;
    e.rs = Resampler();
    e.rs.setup(FILE_RATE, (int)sr);
    e.rev.setup(sr);
    e.vlim.setup(sr, 0.35f, 14, 0.002, 0.15);
    e.mlim.setup(sr, 0.89f, 60, 0.0005, 0.12);
    for (auto* v : e.voices) if (v) v->fx.setup(sr);
}

API int ke_init(void) {
    if (E) return 0;
    E = new Engine();
    for (auto& k : E->knob) k = 1;
    for (auto& b : E->bands) b = 0;
    for (int i = 0; i < MAXV; i++) { E->vOn[i] = false; E->voices[i] = new Voice(); }
    setupRate(48000);
    ma_context_config c = ma_context_config_init();
    c.threadPriority = ma_thread_priority_realtime;
    E->ctxOk = ma_context_init(nullptr, 0, &c, &E->ctx) == MA_SUCCESS;
    E->analysis = std::thread([] {
        Guard g;
        for (int t = 0; !E->quit; t++) {
            auto t0 = std::chrono::steady_clock::now();
            analyze(*E, g, t);
            std::this_thread::sleep_until(t0 + std::chrono::milliseconds(16));
        }
    });
    return E->ctxOk ? 0 : -1;
}

API int ke_devices(int capture, char* out, int len) {
    if (!E || !E->ctxOk) return -1;
    ma_device_info *pi, *ci;
    ma_uint32 pn, cn;
    if (ma_context_get_devices(&E->ctx, &pi, &pn, &ci, &cn) != MA_SUCCESS) return -2;
    auto* a = capture ? ci : pi;
    ma_uint32 n = capture ? cn : pn;
    std::string s = "[";
    for (ma_uint32 i = 0; i < n; i++) {
        ma_device_info full = a[i];
        int ch = 0;
        if (ma_context_get_device_info(&E->ctx, capture ? ma_device_type_capture : ma_device_type_playback, &a[i].id, &full) == MA_SUCCESS && full.nativeDataFormatCount)
            ch = (int)full.nativeDataFormats[0].channels;
        s += std::string(i ? "," : "") + "{\"id\":\"" + hexId(a[i].id) + "\",\"name\":\"" + esc(a[i].name) + "\",\"default\":" +
             (a[i].isDefault ? "true" : "false") + ",\"channels\":" + std::to_string(ch) + "}";
    }
    s += "]";
    if ((int)s.size() + 1 > len) return -3;
    memcpy(out, s.c_str(), s.size() + 1);
    return (int)n;
}

static void settle() {  // ya terminó el fundido: se puede soltar la pista anterior
    if (E->old.load() && E->bankFade.load() >= 1) freeBank(E->old.exchange(nullptr));
    sweep();
}
static void dropSong() {
    Bank* b = E->bank.exchange(nullptr);
    freeBank(b);
    freeBank(E->next.exchange(nullptr));
    freeBank(E->old.exchange(nullptr));
    E->playing = false;
    E->ended = false;
    E->pos = 0;
}

API int ke_output(const char* id) {  // "" = la predeterminada de Windows (y la sigue si cambia)
    if (!E || !E->ctxOk) return -1;
    if (E->outOk) { E->outOk = false; ma_device_uninit(&E->out); }
    ma_device_id did;
    bool has = unhex(id ? id : "", did);
    ma_device_config c = ma_device_config_init(ma_device_type_playback);
    c.playback.pDeviceID = has ? &did : nullptr;
    c.playback.format = ma_format_f32;
    c.playback.channels = 2;
    c.sampleRate = 0;
    c.periodSizeInMilliseconds = 8;
    c.periods = 2;
    c.performanceProfile = ma_performance_profile_low_latency;
    c.wasapi.usage = ma_wasapi_usage_pro_audio;
    c.noClip = MA_TRUE;
    c.dataCallback = onOutput;
    c.notificationCallback = onNotify;
    if (ma_device_init(&E->ctx, &c, &E->out) != MA_SUCCESS) return -2;
    int rate = (int)E->out.sampleRate;
    if (rate != 44100 && rate != 48000) {  // placas a 96 o 192 kHz: se trabaja a 48
        ma_device_uninit(&E->out);
        c.sampleRate = 48000;
        if (ma_device_init(&E->ctx, &c, &E->out) != MA_SUCCESS) return -2;
        rate = 48000;
    }
    if ((double)rate != E->sr) { dropSong(); sweep(true); setupRate(rate); }  // la app vuelve a cargar el tema
    E->latency = (double)(E->out.playback.internalPeriodSizeInFrames * E->out.playback.internalPeriods) / E->out.playback.internalSampleRate;
    E->lost = false;
    if (ma_device_start(&E->out) != MA_SUCCESS) { ma_device_uninit(&E->out); return -3; }
    E->outOk = true;
    return rate;
}
API int ke_lost(void) { return E && E->lost ? 1 : 0; }
API double ke_latency(void) { return E->latency; }
API int ke_rate(void) { return (int)E->sr; }

API void ke_shutdown(void) {
    if (!E) return;
    E->quit = true;
    E->analysis.join();
    if (E->outOk) { E->outOk = false; ma_device_uninit(&E->out); }
    for (auto*& c : E->caps) if (c) { ma_device_uninit(&c->dev); delete c; c = nullptr; }
    dropSong();
    sweep(true);
    if (E->ctxOk) ma_context_uninit(&E->ctx);
    for (auto* v : E->voices) delete v;
    delete E->clip.load();
    delete E;
    E = nullptr;
}

// ------------------------------------------------------------------ tema
static Bank* newBank(int n, const int* knobs) {
    Bank* b = new Bank();
    for (int i = 0; i < n; i++) { b->tracks.push_back(std::make_unique<Track>()); b->tracks.back()->knob = knobs[i]; }
    return b;
}
static Bank* pendingBank = nullptr;

// Carga pistas en segundo plano. Cuando están (ke_load_state = 1), ke_use las pone a sonar.
API void ke_load(int n, const int* knobs, const char** paths) {
    sweep();
    freeBank(pendingBank);
    Bank* b = pendingBank = newBank(n, knobs);
    std::vector<std::string> p(paths, paths + n);
    b->th = std::thread(loadBank, b, p);
}
API void ke_follow(int n, const int* knobs, const char** paths, double seconds) {
    sweep();
    freeBank(pendingBank);
    Bank* b = pendingBank = newBank(n, knobs);
    int64_t in = (int64_t)(seconds * FILE_RATE + 0.5);
    b->total = E->rs.outLen(in);
    for (auto& t : b->tracks) t->pcm.assign((size_t)b->total * 2, 0);
    std::vector<std::string> p(paths, paths + n);
    b->th = std::thread(followBank, b, p, in);
}
API int ke_load_state(float* progress) {  // 0 = cargando, 1 = lista, -1 = falló, 2 = no hay nada cargando
    if (!pendingBank) return 2;
    if (progress) *progress = pendingBank->progress;
    return pendingBank->failed ? -1 : pendingBank->ready ? 1 : 0;
}
API void ke_cancel_load(void) { freeBank(pendingBank); pendingBank = nullptr; }
// keep = 1: reemplaza las pistas que suenan sin cortar (mismo lugar del tema)
API int ke_use(int keep) {
    if (!pendingBank || !pendingBank->ready) return -1;
    Bank* b = pendingBank;
    pendingBank = nullptr;
    if (keep && E->bank.load()) {
        freeBank(E->next.exchange(b));
    } else {
        dropSong();
        E->bankFade = 1;
        E->bank = b;
    }
    return 0;
}
API void ke_unload(void) { dropSong(); sweep(); }
API double ke_duration(void) { Bank* b = E->bank; return b ? b->total / E->sr : 0; }
API double ke_available(void) { Bank* b = E->bank; return b ? b->avail / E->sr : 0; }
API void ke_play(void) { E->ended = false; E->playing = true; }
API void ke_pause(void) { E->playing = false; }
API int ke_state(void) { settle(); return (E->playing ? 1 : 0) | (E->ended ? 2 : 0) | (E->waiting ? 4 : 0); }
API void ke_seek(double t) {
    Bank* b = E->bank;
    if (!b) return;
    int64_t p = (int64_t)(std::max(0.0, t) * E->sr);
    p = std::min(p, std::max<int64_t>(0, b->total - (int64_t)(0.05 * E->sr)));
    E->seekTo = p;
    if (!E->outOk) { E->pos = p; }
    E->cbPos = p;
}
// Lo que se está escuchando en este instante (descuenta lo que todavía está en la placa)
API double ke_position(void) {
    int64_t sk = E->seekTo.load();
    if (sk >= 0) return sk / E->sr;
    double p = E->cbPos.load() / E->sr;
    if (E->playing && !E->waiting) {
        p += std::min(0.1, std::max(0.0, nowSec() - E->cbTime.load()));
        p -= E->latency.load() + E->extraDelay.load();
    }
    return std::max(0.0, p);
}
API void ke_delay(float s) { E->extraDelay = s; }  // demora de la tele
API void ke_knob(int k, float v) { if (k >= 0 && k < KNOBS) E->knob[k] = std::max(0.f, v); }
API void ke_master(float v) { E->master = std::max(0.f, v); }
API float ke_energy(void) { return E->energy; }
API void ke_bands(float* out) { for (int i = 0; i < BANDS; i++) out[i] = E->bands[i]; }

// ------------------------------------------------------------------ micrófonos
static int freeVoice() {
    for (int i = 0; i < MAXV; i++) if (!E->vOn[i] && !E->voices[i]->live) return i;
    return -1;
}
static void resetVoice(Voice& v) {
    v.wr = 0; v.rd = 0; v.primed = false; v.gain = 1; v.curGain = 0; v.midi = -1; v.level = 0; v.underruns = 0; v.calm = 0;
    std::fill(v.ring.begin(), v.ring.end(), 0.f);
    v.fx = VoiceFx();
    v.fx.setup(E->sr);
}
API int ke_mic_open(const char* id, int ch) {  // ch: 0 = mezcla, 1 = izquierdo, 2 = derecho. Devuelve el número de voz
    if (!E->ctxOk) return -1;
    int vi = freeVoice();
    if (vi < 0) return -2;
    std::string sid = id ? id : "";
    int ci = -1;
    for (int i = 0; i < MAXV; i++) if (E->caps[i] && E->caps[i]->id == sid) ci = i;
    if (ci < 0) {
        for (int i = 0; i < MAXV; i++) if (!E->caps[i]) { ci = i; break; }
        if (ci < 0) return -2;
        Capture* c = new Capture();
        c->id = sid;
        ma_device_id did;
        bool has = unhex(sid, did);
        ma_device_config cfg = ma_device_config_init(ma_device_type_capture);
        cfg.capture.pDeviceID = has ? &did : nullptr;
        cfg.capture.format = ma_format_f32;
        cfg.capture.channels = 0;
        cfg.sampleRate = 0;
        cfg.periodSizeInMilliseconds = 5;
        cfg.periods = 2;
        cfg.performanceProfile = ma_performance_profile_low_latency;
        cfg.wasapi.usage = ma_wasapi_usage_pro_audio;
        cfg.dataCallback = onCapture;
        cfg.pUserData = (void*)(intptr_t)ci;
        if (ma_device_init(&E->ctx, &cfg, &c->dev) != MA_SUCCESS) { delete c; return -3; }
        c->channels = (int)c->dev.capture.channels;
        E->caps[ci] = c;
    }
    Capture* c = E->caps[ci];
    Voice& v = *E->voices[vi];
    resetVoice(v);
    v.device = ci;
    v.ch = c->channels < 2 ? 0 : ch;
    v.srcRate = (int)c->dev.sampleRate;
    v.minTarget = 0.006f;
    v.target = 0.010f;
    v.live = true;
    E->vOn[vi].store(true, std::memory_order_release);
    if (c->refs++ == 0 && ma_device_start(&c->dev) != MA_SUCCESS) {
        E->vOn[vi] = false; v.live = false;
        ma_device_uninit(&c->dev);
        delete c;
        E->caps[ci] = nullptr;
        return -3;
    }
    return vi;
}
API int ke_phone_open(void) {
    int vi = freeVoice();
    if (vi < 0) return -2;
    Voice& v = *E->voices[vi];
    resetVoice(v);
    v.device = -1;
    v.ch = 0;
    v.minTarget = 0.025f;
    v.target = 0.045f;
    v.live = true;
    E->vOn[vi].store(true, std::memory_order_release);
    return vi;
}
API void ke_phone_push(int vi, const int16_t* pcm, int n, int rate) {
    if (vi < 0 || vi >= MAXV || !E->vOn[vi] || E->voices[vi]->device != -1) return;
    Voice& v = *E->voices[vi];
    if (rate >= 8000 && rate <= 96000) v.srcRate = rate;
    uint64_t w = v.wr.load();
    for (int i = 0; i < n; i++) v.push(pcm[i] / 32768.f, w + i);
    v.wr.store(w + n, std::memory_order_release);
}
API void ke_voice_close(int vi) {
    if (vi < 0 || vi >= MAXV || !E->vOn[vi]) return;
    E->vOn[vi] = false;
    Voice* v = E->voices[vi];
    int ci = v->device;
    v->device = -2;
    if (ci >= 0 && E->caps[ci] && --E->caps[ci]->refs <= 0) {
        ma_device_uninit(&E->caps[ci]->dev);
        delete E->caps[ci];
        E->caps[ci] = nullptr;
    }
    std::this_thread::sleep_for(std::chrono::milliseconds(12));  // que el hilo de audio termine de usarla
    v->live = false;
}
API int ke_mic_channels(int vi) {
    int c = vi >= 0 && vi < MAXV && E->vOn[vi] ? E->voices[vi]->device : -1;
    return c >= 0 && E->caps[c] ? E->caps[c]->channels : 1;
}
API void ke_voice_gain(int vi, float g) { if (vi >= 0 && vi < MAXV) E->voices[vi]->gain = g; }
API int ke_voice_read(int vi, float* midi, float* level) {
    if (vi < 0 || vi >= MAXV || !E->vOn[vi]) { *midi = -1; *level = 0; return -1; }
    *midi = E->voices[vi]->midi;
    *level = E->voices[vi]->level;
    return 0;
}
API double ke_voice_latency(int vi) {  // demora estimada del retorno, en segundos
    if (vi < 0 || vi >= MAXV || !E->vOn[vi]) return 0;
    Voice& v = *E->voices[vi];
    double in = 0;
    if (v.device >= 0 && E->caps[v.device]) { auto& d = E->caps[v.device]->dev; in = (double)d.capture.internalPeriodSizeInFrames / d.capture.internalSampleRate; }
    return in + v.target + E->latency;
}
API int ke_voice_underruns(int vi) { return vi >= 0 && vi < MAXV ? E->voices[vi]->underruns.load() : 0; }
API void ke_fx(float gate, int tune, unsigned scale) { E->gate = gate; E->tune = tune; E->scale = scale; }
API void ke_ref(float midi) { E->ref = midi; }
API void ke_monitor(float volume, float reverb) { E->monitor = volume; E->wet = reverb; }
API void ke_guard(int on, int reset) {
    E->guardOn = on != 0;
    if (!on || reset) for (auto& c : E->nc) if (c.freq > 0) { c.freq = 0; c.depth = 0; c.ver++; }
}
API int ke_howls(float* freq) { if (freq) *freq = E->howlFreq; return E->howls; }

// ------------------------------------------------------------------ avance del tema y sonidos
API void ke_preview(int n, const char** paths, double t, double seconds) {
    int token = ++E->clipToken;
    if (Clip* c = E->clip.load()) c->want = 0;
    std::vector<std::string> p(paths, paths + n);
    std::thread([p, t, seconds, token] {
        int64_t want = (int64_t)(seconds * FILE_RATE);
        std::vector<int32_t> sum((size_t)want * 2, 0);
        int64_t mx = 0;
        for (auto& path : p) {
            if (token != E->clipToken) return;
            ma_decoder d;
            if (decoderOpen(path.c_str(), &d) != MA_SUCCESS) continue;
            ma_decoder_seek_to_pcm_frame(&d, (ma_uint64)(std::max(0.0, t) * FILE_RATE));
            std::vector<int16_t> raw((size_t)want * 2);
            ma_uint64 r = 0;
            ma_decoder_read_pcm_frames(&d, raw.data(), want, &r);
            ma_decoder_uninit(&d);
            for (size_t i = 0; i < (size_t)r * 2; i++) sum[i] += raw[i];
            mx = std::max(mx, (int64_t)r);
        }
        if (!mx || token != E->clipToken) return;
        std::vector<int16_t> mix((size_t)mx * 2), o;
        for (size_t i = 0; i < mix.size(); i++) mix[i] = (int16_t)std::max(-32768, std::min(32767, sum[i]));
        int64_t len = E->rs.outLen(mx);
        o.resize((size_t)len * 2);
        E->rs.run(mix.data(), mx, o.data(), 0, len);
        Clip* c = new Clip();
        c->l.resize(len);
        c->r.resize(len);
        for (int64_t i = 0; i < len; i++) { c->l[i] = o[2 * i] / 32768.f; c->r[i] = o[2 * i + 1] / 32768.f; }
        if (token != E->clipToken) { delete c; return; }
        Clip* prev = E->clip.exchange(c);
        std::this_thread::sleep_for(std::chrono::milliseconds(200));
        delete prev;
    }).detach();
}
API void ke_preview_stop(void) { ++E->clipToken; if (Clip* c = E->clip.load()) c->want = 0; }
API double ke_preview_pos(void) { Clip* c = E->clip.load(); return c && c->want > 0 && c->pos < (int64_t)c->l.size() ? c->pos / E->sr : -1; }
API void ke_preview_volume(float v) { E->clipVol = v; }

API void ke_sfx_volume(float v) { E->sfxVol = v; }
static void addSynth(Synth s) {
    ma_spinlock_lock(&E->synLock);
    for (auto& x : E->syn) if (!x.on) { x = s; break; }
    ma_spinlock_unlock(&E->synLock);
}
API void ke_tone(float freq, float dur, int type, float gain, float at, float slide, float attack) {
    Synth s;
    s.on = true; s.type = type; s.freq = freq; s.dur = dur; s.gain = gain; s.at = at; s.slide = slide; s.att = attack;
    addSynth(s);
}
API void ke_noise(float dur, float gain, float freq, float q, float at, float sweep) {
    Synth s;
    s.on = s.noise = true; s.dur = dur; s.gain = gain; s.freq = freq; s.att = q; s.at = at; s.slide = sweep;
    s.bp.bandpass(E->sr, freq, q);
    s.seed = (uint32_t)(nowSec() * 1e6) | 1;
    addSynth(s);
}

// Sin placa de sonido (pruebas): genera n cuadros como si los pidiera el hilo de audio.
API void ke_render(float* out, int n) {
    while (n > 0) { int k = std::min(n, 256); render(*E, out, k); out += k * 2; n -= k; }
}
API void ke_test_analyze(void) { static Guard g; static int t = 0; analyze(*E, g, t); t += 3; }
