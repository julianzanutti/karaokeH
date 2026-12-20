"""La nota que se canta en cada momento (cada 20 ms), a partir de la voz separada.

Autocorrelación normalizada (la "NSDF" de McLeod) calculada de una vez para todo el tema con FFT, y después el camino
más creíble entre los candidatos de cada cuadro (Viterbi): premia los picos claros y castiga los saltos de octava.
Hace lo mismo que pYIN de librosa en ~1 s en vez de ~14 s y sin arrastrar numba.
"""
from __future__ import annotations

import numpy as np

HOP_S = 0.02
FMIN, FMAX = 70.0, 1000.0
WIN = 1024  # 64 ms a 16 kHz
CANDS = 6


def nsdf(y: np.ndarray, sr: int, hop: int, block: int = 2048, fmin: float = FMIN,
         fmax: float = FMAX) -> tuple[np.ndarray, int, int]:
    lo, hi = int(sr / fmax), int(np.ceil(sr / fmin)) + 2
    size = WIN + hi
    pad = np.pad(y, (size // 2, size))
    frames = np.lib.stride_tricks.sliding_window_view(pad, size)[: len(y) + 1: hop]
    nfft = 2048 if size + WIN <= 2048 else 4096
    out = np.empty((len(frames), hi + 1), np.float32)
    for i in range(0, len(frames), block):
        f = frames[i:i + block].astype(np.float32)
        a = np.fft.rfft(f[:, :WIN], nfft)
        b = np.fft.rfft(f, nfft)
        ac = np.fft.irfft(np.conj(a) * b, nfft)[:, : hi + 1]
        cs = np.concatenate([np.zeros((len(f), 1), np.float64), np.cumsum(f.astype(np.float64) ** 2, 1)], 1)
        e0 = cs[:, WIN: WIN + 1]
        el = cs[:, WIN: WIN + hi + 1] - cs[:, : hi + 1]
        out[i:i + block] = 2 * ac / np.maximum(e0 + el, 1e-9)
    return out, lo, hi


def track(y: np.ndarray, sr: int = 16000, fmin: float = FMIN, fmax: float = FMAX) -> tuple[np.ndarray, np.ndarray]:
    """(nota MIDI por cuadro o NaN, claridad 0..1). fmin/fmax: el registro (la voz por defecto; el bajo, más abajo)."""
    hop = int(sr * HOP_S)
    r, lo, hi = nsdf(y, sr, hop, fmin=fmin, fmax=fmax)
    T = len(r)
    mid = r[:, lo:hi]
    peak = (mid > r[:, lo - 1:hi - 1]) & (mid >= r[:, lo + 1:hi + 1]) & (mid > 0.3)
    val = np.where(peak, mid, -1.0)
    idx = np.argpartition(-val, CANDS, axis=1)[:, :CANDS]
    v = np.take_along_axis(val, idx, 1)
    lag = idx + lo
    rows = np.arange(T)[:, None]
    a, b, c = r[rows, lag - 1], r[rows, lag], r[rows, lag + 1]
    den = a - 2 * b + c
    shift = np.where(np.abs(den) > 1e-9, (a - c) / (2 * np.where(den == 0, 1, den)), 0)
    midi = 69 + 12 * np.log2(sr / (lag + np.clip(shift, -0.5, 0.5)) / 440)
    best = np.maximum(v.max(1, keepdims=True), 1e-3)
    # el período de verdad es el primer pico casi tan alto como el mayor: los múltiplos (octavas de abajo) pagan
    emit = np.where(v > 0, v * 2.2 - 0.016 * (lag - lo) / (hi - lo) * 12 - 1.5 * np.maximum(0, 0.9 * best - v), -50.0)
    unv = 2.2 * 0.43  # quedarse callado vale lo que un pico de 0,43
    score = np.concatenate([emit[0], [unv]])
    back = np.zeros((T, CANDS + 1), np.int8)
    for t in range(1, T):
        d = np.abs(midi[t][:, None] - midi[t - 1][None])
        jump = np.minimum(0.06 * d + 0.25 * (d > 2.5), 1.2)
        voiced = score[:CANDS][None] - jump
        k = voiced.argmax(1)
        best_v = voiced[np.arange(CANDS), k]
        from_u = score[CANDS] - 0.25
        back[t, :CANDS] = np.where(best_v >= from_u, k, CANDS)
        new = np.maximum(best_v, from_u) + emit[t]
        ku = int(score[:CANDS].argmax())
        stay, off = score[CANDS], score[ku] - 0.25
        back[t, CANDS] = CANDS if stay >= off else ku
        score = np.concatenate([new, [max(stay, off) + unv]])
        score -= score.max()
    out = np.full(T, np.nan)
    clar = np.zeros(T)
    s = int(score.argmax())
    for t in range(T - 1, -1, -1):
        if s < CANDS:
            out[t], clar[t] = midi[t, s], v[t, s]
        s = int(back[t, s])
    return out, clar


def smooth(midi: np.ndarray, loud: np.ndarray) -> np.ndarray:
    """Mediana corta, sin los pedacitos de menos de 80 ms. Devuelve nota*10 (0 = no canta)."""
    ok = np.isfinite(midi) & loud
    filled = np.where(ok, midi, 0.0)
    p = np.pad(filled, 2, mode="edge")
    med = np.median(np.lib.stride_tricks.sliding_window_view(p, 5), axis=1)
    ok &= med > 0
    edge = np.flatnonzero(np.diff(np.concatenate([[0], ok.astype(np.int8), [0]])))
    for a, b in zip(edge[::2], edge[1::2]):
        if b - a < 4:
            ok[a:b] = False
    return np.where(ok, np.round(med * 10), 0).astype(int)


def reference(y: np.ndarray, sr: int = 16000) -> dict:
    """{"hop": 0.02, "midi": [nota*10 o 0]} de la voz original."""
    midi, _ = track(y, sr)
    hop = int(sr * HOP_S)
    p = np.pad(y, (WIN // 2, WIN))
    cs = np.concatenate([[0.0], np.cumsum(p.astype(np.float64) ** 2)])
    st = np.arange(len(midi)) * hop
    rms = np.sqrt((cs[np.minimum(st + WIN, len(p))] - cs[st]) / WIN)
    pos = rms[rms > 0]
    thr = max(1e-4, float(np.percentile(pos, 30))) if len(pos) else 1e-4
    return {"hop": HOP_S, "midi": smooth(midi, rms > thr).tolist()}
