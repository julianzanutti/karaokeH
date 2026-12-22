"""Acordes de un tema, para ensayar con un instrumento.

1. Cifrado de internet: Ultimate Guitar (el más votado) o LaCuerda. Trae los acordes sobre la letra y las partes.
2. Audio: con la batería separada se sacan el pulso y los compases; con el bajo y el resto, el croma de cada pulso.
3. Se juntan: el cifrado dice QUÉ acordes tiene el tema (y en qué tono está escrito, con o sin cejilla); el audio dice
   CUÁNDO suena cada uno. Sin cifrado se detectan solo del audio (mayores, menores y séptimas).
4. Las líneas del cifrado se ubican en el tiempo comparándolas con la letra sincronizada.

Resultado: acordes.json en la carpeta del tema (y toques.json, ver toques.py). Todo en numpy, en el procesador.
Si cambia la forma de medir se sube VERSION: los temas viejos se rehacen solos cuando no hay nada que hacer (`again`).
"""
from __future__ import annotations

import difflib
import html
import json
import logging
import re
from pathlib import Path
from typing import Any

import numpy as np

from . import teoria as K
from .correcciones import apply_edits, clean_edits, real_bpm
from .lyrics import norm

log = logging.getLogger("karaoke.acordes")
VERSION = 3  # 3: tiempos centrados y afinados al golpe, afinación de la grabación, partes sin letra en su lugar
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0 Safari/537.36", "Accept-Language": "es-AR,es;q=0.9,en;q=0.6"}
SR = 11025
HOP = 512


# ================================================================ cifrado de internet
def _client():
    import httpx

    return httpx.Client(headers=UA, follow_redirects=True, timeout=12)


def _similar(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, norm(a), norm(b)).ratio()


def _clean_title(track: str) -> str:
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", track or "")
    t = re.sub(r"(?i)\b(official|video|oficial|audio|lyrics?|letra|remaster(ed)?|hd|4k|en vivo|live)\b", " ", t)
    return re.sub(r"\s+", " ", t).strip(" -")


def search_ug(artist: str, track: str, client: Any = None) -> list[dict]:
    """Candidatos de Ultimate Guitar (solo cifrados con acordes), mejor primero."""
    from urllib.parse import quote

    c = client or _client()
    q = f"{artist} {_clean_title(track)}".strip()
    r = c.get(f"https://www.ultimate-guitar.com/search.php?search_type=title&value={quote(q)}")
    m = re.search(r'class="js-store" data-content="([^"]+)"', r.text)
    if not m:
        return []
    data = json.loads(html.unescape(m.group(1)))
    res = (((data.get("store") or {}).get("page") or {}).get("data") or {}).get("results") or []
    out = []
    for x in res:
        if x.get("type") != "Chords" or not x.get("tab_url"):
            continue
        sa, st = _similar(x.get("artist_name", ""), artist), _similar(x.get("song_name", ""), _clean_title(track))
        if st < 0.55 or (artist and sa < 0.45):
            continue
        votes = float(x.get("votes") or 0)
        score = st * 3 + sa * 2 + float(x.get("rating") or 0) * np.log1p(votes) / 5
        out.append({"site": "Ultimate Guitar", "url": x["tab_url"], "score": score, "votes": int(votes),
                    "rating": round(float(x.get("rating") or 0), 2), "artist": x.get("artist_name"),
                    "title": x.get("song_name")})
    return sorted(out, key=lambda x: -x["score"])


def fetch_ug(url: str, client: Any = None) -> dict | None:
    c = client or _client()
    r = c.get(url)
    m = re.search(r'class="js-store" data-content="([^"]+)"', r.text)
    if not m:
        return None
    data = json.loads(html.unescape(m.group(1)))
    tv = ((data.get("store") or {}).get("page") or {}).get("data", {}).get("tab_view") or {}
    content = (tv.get("wiki_tab") or {}).get("content") or ""
    if not content:
        return None
    meta = tv.get("meta") or {}
    capo = int(meta.get("capo") or 0)
    text = re.sub(r"\[/?tab\]", "", content).replace("\r", "")
    lines = []
    for raw in text.split("\n"):
        if re.fullmatch(r"\s*\[[^\]]*\]\s*", raw) and "[ch]" not in raw:
            lines.append({"kind": "section", "text": raw.strip()[1:-1].strip()})
            continue
        chords, plain, col = [], "", 0
        for part in re.split(r"(\[ch\].*?\[/ch\])", raw):
            mm = re.fullmatch(r"\[ch\](.*?)\[/ch\]", part)
            if mm:
                chords.append({"col": len(plain), "n": mm.group(1).strip()})
                plain += mm.group(1).strip()
            else:
                plain += part
        lines.append(_line(plain, chords))
    return {"lines": _tidy(lines), "capo": capo}


def search_lacuerda(artist: str, track: str, client: Any = None) -> list[dict]:
    """LaCuerda.net: la dirección se arma con el nombre (artista_tema), sin buscador."""
    c = client or _client()

    def slug(s: str) -> str:
        return re.sub(r"\s+", "_", norm(s))

    out = []
    for a in {slug(artist), slug(artist.split(" y ")[0])}:
        u = f"https://acordes.lacuerda.net/{a}/{slug(_clean_title(track))}.shtml"
        try:
            r = c.get(u)
        except Exception:  # noqa: BLE001
            continue
        if r.status_code == 200 and "<PRE>" in r.text.upper():
            out.append({"site": "LaCuerda", "url": u, "score": 1.0, "votes": 0, "rating": 0, "artist": artist,
                        "title": track, "_html": r.text})
    return out


def fetch_lacuerda(page: str) -> dict | None:
    m = re.search(r"<div id=t_body><PRE>(.*?)</PRE>", page, re.S | re.I)
    if not m:
        return None
    body = m.group(1).replace("\r", "")
    body = re.sub(r"<div></div>", "", body)
    lines = []
    for raw in body.split("\n"):
        chords, plain = [], ""
        for part in re.split(r"(<A>.*?</A>)", raw, flags=re.I):
            mm = re.fullmatch(r"<A>(.*?)</A>", part, re.I)
            if mm:
                chords.append({"col": len(plain), "n": html.unescape(mm.group(1)).strip()})
                plain += html.unescape(mm.group(1)).strip()
            else:
                plain += html.unescape(re.sub(r"<[^>]+>", "", part))
        if re.fullmatch(r"\s*[A-Za-zÁÉÍÓÚáéíóú ]+\s*:\s*", plain) and not chords:
            lines.append({"kind": "section", "text": plain.strip().rstrip(":")})
            continue
        lines.append(_line(plain, chords))
    capo = 0
    cm = re.search(r"(?i)(cejilla|capo)\D{0,12}(\d+)", body)
    if cm:
        capo = int(cm.group(2))
    return {"lines": _tidy(lines), "capo": capo}


def _line(plain: str, chords: list[dict]) -> dict:
    plain = plain.rstrip()
    chords = [c for c in chords if K.is_chord(c["n"])]
    rest = plain
    for c in sorted(chords, key=lambda c: -c["col"]):
        rest = rest[: c["col"]] + " " * len(c["n"]) + rest[c["col"] + len(c["n"]):]
    if chords and not re.search(r"[A-Za-zÁÉÍÓÚáéíóúñ]{2,}", re.sub(r"\(x?\d+\)|x\d+", "", rest)):
        return {"kind": "chords", "text": plain, "chords": chords}
    if chords:
        return {"kind": "mixed", "text": plain, "chords": chords}
    return {"kind": "lyric" if plain.strip() else "blank", "text": plain}


def _tidy(lines: list[dict]) -> list[dict]:
    """Junta cada renglón de acordes con el de letra que tiene abajo (lo que se canta con esos acordes)."""
    out: list[dict] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        if ln["kind"] == "chords" and nxt and nxt["kind"] == "lyric":
            out.append({"kind": "sung", "text": nxt["text"], "chords": ln["chords"]})
            i += 2
            continue
        if ln["kind"] == "blank" and out and out[-1]["kind"] == "blank":
            i += 1
            continue
        out.append(ln)
        i += 1
    while out and out[0]["kind"] == "blank":
        out.pop(0)
    while out and out[-1]["kind"] == "blank":
        out.pop()
    return out


def find_sheet(artist: str, track: str) -> dict | None:
    """El mejor cifrado que se encuentre. None sin internet o si ninguna página lo tiene."""
    try:
        with _client() as c:
            for cand in search_ug(artist, track, c)[:3]:
                try:
                    s = fetch_ug(cand["url"], c)
                except Exception as e:  # noqa: BLE001
                    log.info("Ultimate Guitar falló: %s", e)
                    continue
                if s and _chords_in(s):
                    return {**s, "source": {k: cand[k] for k in ("site", "url", "votes", "rating", "artist", "title")}}
            for cand in search_lacuerda(artist, track, c):
                s = fetch_lacuerda(cand.pop("_html"))
                if s and _chords_in(s):
                    return {**s, "source": {k: cand[k] for k in ("site", "url", "votes", "rating", "artist", "title")}}
    except Exception as e:  # noqa: BLE001 - sin internet se detectan solo del audio
        log.info("No se pudo buscar el cifrado: %s", e)
    return None


def sheet_from_url(url: str) -> dict | None:
    """Un cifrado elegido a mano (pegando el enlace)."""
    url = url.strip()
    with _client() as c:
        if "ultimate-guitar.com" in url:
            s = fetch_ug(url, c)
            site = "Ultimate Guitar"
        elif "lacuerda.net" in url:
            s = fetch_lacuerda(c.get(url).text)
            site = "LaCuerda"
        else:
            return None
    if not s or not _chords_in(s):
        return None
    return {**s, "source": {"site": site, "url": url, "votes": 0, "rating": 0, "artist": "", "title": ""}}


def _chords_in(sheet: dict) -> list[str]:
    return [c["n"] for ln in sheet["lines"] for c in ln.get("chords", [])]


# ================================================================ audio
def _mono(path: Path) -> np.ndarray:
    import soundfile as sf
    import soxr

    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return soxr.resample(x.mean(1), sr, SR, quality="LQ").astype(np.float32)


def _stft_mag(x: np.ndarray, n_fft: int, hop: int = HOP) -> np.ndarray:
    """(cuadros, frecuencias). El cuadro i está CENTRADO en i * hop: sin eso cada tiempo salía media ventana antes
    (46 ms en los pulsos, 186 ms en el croma) y los acordes cambiaban un pulso antes que la música."""
    x = np.pad(x, (n_fft // 2, n_fft // 2))
    win = np.hanning(n_fft).astype(np.float32)
    frames = np.lib.stride_tricks.sliding_window_view(x, n_fft)[::hop]
    out = np.empty((len(frames), n_fft // 2 + 1), np.float32)
    for i in range(0, len(frames), 1024):  # de a tandas: entero pedía 600 MB en un tema largo
        out[i:i + 1024] = np.abs(np.fft.rfft(frames[i:i + 1024] * win, axis=1))
    return out


# ---- pulso: los ataques se miran cada 5 ms (con cuadros de 46 ms cada pulso bailaba hasta 23 ms)
FINE = 55
DT = FINE / SR


def onset_env(x: np.ndarray) -> np.ndarray:
    """Cuánto ataca la música en cada momento (i * DT). Medido contra los golpes de 16 temas: corrido 0 a 3 ms."""
    S = np.log1p(100 * _stft_mag(x, 256, FINE))
    flux = np.concatenate([[0], np.maximum(0, np.diff(S, axis=0)).sum(1)])
    return flux / (float(np.percentile(flux, 99)) + 1e-9)


def _level(x: np.ndarray, n: int) -> np.ndarray:
    """Volumen alrededor de cada momento (i * DT), en ventanas de 3 s."""
    w = int(3 * SR)
    cs = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
    at = np.arange(n) * FINE
    return np.sqrt((cs[np.clip(at + w // 2, 0, len(x))] - cs[np.clip(at - w // 2, 0, len(x))]) / w)


def pulse_env(drums: np.ndarray | None, band: np.ndarray) -> np.ndarray:
    """Los ataques que marcan el pulso: la batería y, donde no toca (intro, cortes, temas sin batería), el resto."""
    rest = onset_env(band)
    if drums is None:
        return rest
    hits = onset_env(drums)
    n = min(len(hits), len(rest))
    ref = 0.25 * max(float(np.percentile(_level(drums, n), 90)), 0.3 * float(np.percentile(_level(band, n), 90)))
    there = np.clip(_level(drums, n) / (ref + 1e-9), 0, 1)
    return hits[:n] * there + rest[:n] * (1 - there)


def _blur(x: np.ndarray, sd: float) -> np.ndarray:
    k = np.arange(-int(4 * sd), int(4 * sd) + 1)
    g = np.exp(-0.5 * (k / sd) ** 2)
    return np.convolve(x, g / g.sum(), "same")


def tempo_of(env: np.ndarray, hint: float = 0.0) -> float:
    """Pulsos por minuto. Se pide que el pulso se repita también cada 2 y cada 4: así no gana el que va de a tres
    contra dos (un tema de 94 salía a 62). hint = el tempo que ya tenía el tema: ante la duda (81 o 162) se respeta."""
    e = np.maximum(0, env - np.convolve(env, np.ones(int(0.4 / DT)) / int(0.4 / DT), "same"))
    n = len(e)
    size = 1 << int(np.ceil(np.log2(2 * n)))
    ac = _blur(np.fft.irfft(np.abs(np.fft.rfft(e, size)) ** 2)[:n], 0.01 / DT)
    bpm = np.exp(np.linspace(np.log(60), np.log(200), 700))
    lag = 60 / bpm / DT
    score = sum(w * np.interp(lag * k, np.arange(n), ac, right=0) for k, w in ((1, 1.0), (2, 0.5), (4, 0.25)))
    score = score * np.exp(-0.5 * (np.log2(bpm / 115) / 0.9) ** 2)  # se prefieren tempos de canción
    if hint:
        score = np.where(np.abs(bpm / hint - 1) < 0.04, score * 1.25, score)
    return float(bpm[int(np.argmax(score))])


def beats_of(env: np.ndarray, hint: float = 0.0) -> tuple[float, np.ndarray]:
    """Tempo (pulsos por minuto) y momento de cada pulso (s), con programación dinámica (Ellis 2007) y después
    ajustados al ataque de verdad."""
    e = _blur(env, 0.012 / DT)
    e = np.maximum(0, e - np.convolve(e, np.ones(int(0.74 / DT)) / int(0.74 / DT), "same"))
    bpm = tempo_of(e, hint)
    n = len(e) // 2  # para el camino alcanza con pasos de 10 ms
    e = e[: n * 2].reshape(n, 2).max(1)
    e /= e.std() + 1e-9
    period = 60 / bpm / (2 * DT)
    lo, hi = int(round(period * 0.5)), int(round(period * 2))
    pen = -300 * np.log(np.arange(hi, lo - 1, -1) / period) ** 2
    best = np.concatenate([np.full(hi, -1e9), np.zeros(n)])  # best[hi + t]: lo mejor que termina en t
    back = np.full(n, -1)
    for t in range(n):
        if t < lo:
            best[hi + t] = e[t]
            continue
        sc = best[t: t + hi - lo + 1] + pen
        j = int(sc.argmax())
        best[hi + t], back[t] = e[t] + sc[j], t - hi + j
    tail = min(n, int(period * 2))
    t = int(np.argmax(best[-tail:])) + n - tail
    path = []
    while t >= 0:
        path.append(t)
        t = back[t]
    return round(bpm, 1), _on_the_hit(np.array(path[::-1], float) * 2 * DT, env)


def _on_the_hit(beats: np.ndarray, env: np.ndarray) -> np.ndarray:
    """Cada pulso, al ataque que tiene al lado (hasta 50 ms), siguiendo a sus vecinos: un golpe corrido o que falta no
    lo mueve. Donde nadie marca el pulso se reparte parejo entre los que sí."""
    n = len(beats)
    if n < 8:
        return beats
    off = np.arange(-int(0.05 / DT), int(0.05 / DT) + 1)
    near = np.clip(np.round(beats / DT).astype(int)[:, None] + off, 0, len(env) - 1)
    v = env[near] * np.exp(-0.5 * (off * DT / 0.025) ** 2)
    j = v.argmax(1)
    hit = beats + off[j] * DT
    sure = np.clip(v[np.arange(n), j], 0, 1)
    sure[sure < 0.15] = 0
    k = np.arange(-3, 4)
    pad = lambda a: np.pad(a, 3)  # noqa: E731
    at = np.arange(n)[:, None] + k + 3
    trust = np.ones(n)
    out = hit
    for _ in range(3):  # una recta por los 7 de alrededor; los que quedan lejos de ella pesan cada vez menos
        w = (pad(sure * trust)[at] + 1e-6 * pad(np.ones(n))[at]) * (1 - np.abs(k) / 4)
        y, W = pad(hit)[at], w.sum(1)
        mk, my = (w * k).sum(1) / W, (w * y).sum(1) / W
        var = (w * (k - mk[:, None]) ** 2).sum(1)
        slope = (w * (k - mk[:, None]) * (y - my[:, None])).sum(1) / np.maximum(var, 1e-12)
        out = my - slope * mk
        trust = 1 / (1 + ((hit - out) / 0.012) ** 2)
    good = np.flatnonzero(((pad(sure * trust)[at] > 0.1).sum(1) >= 3))
    if len(good) < 8:
        return beats
    idx = np.arange(n)
    even = np.interp(idx, good, out[good])
    for ends, side in ((good[:16], idx < good[0]), (good[-16:], idx > good[-1])):
        if side.any():  # antes del primer golpe y después del último: el tempo que se traía
            per, zero = np.polyfit(ends, out[ends], 1)
            anchor = good[0] if side[0] else good[-1]
            even[side] = out[anchor] + per * (idx[side] - anchor)
    out = np.where(np.isin(idx, good), out, even)
    out = out[(out >= 0) & (out <= len(env) * DT)]
    return out


def tuning(xs: list[np.ndarray]) -> float:
    """Cuántos centésimos de semitono (-50 a 50) está la grabación por encima del La 440: muchos temas viejos o en vivo
    no están a 440 y la guitarra afinada con el celular suena desafinada contra ellos.
    Cada pico claro del espectro dice qué tan lejos cae de la nota más cercana; se promedian como ángulos (49 y -49 son
    casi lo mismo). Solo hasta 1000 Hz: de ahí para arriba mandan los armónicos impares, que no caen en la escala."""
    size, acc = 8192, 0j
    win = np.hanning(size).astype(np.float32)
    lo, hi = int(75 * size / SR), int(1000 * size / SR)
    for x in xs:
        if len(x) < size:
            continue
        frames = np.lib.stride_tricks.sliding_window_view(x, size)[::size // 2]
        for i in range(0, len(frames), 256):
            m = np.abs(np.fft.rfft(frames[i:i + 256] * win, axis=1))[:, : hi + 2]
            a, b, c = m[:, lo - 1:hi - 1], m[:, lo:hi], m[:, lo + 1:hi + 1]
            peak = (b > a) & (b >= c) & (b > 0.1 * m.max(1, keepdims=True)) & (b > 1.0)
            if not peak.any():
                continue
            la, lb, lc = (np.log(v[peak] + 1e-9) for v in (a, b, c))
            bins = np.nonzero(peak)[1] + lo + 0.5 * (la - lc) / (la - 2 * lb + lc - 1e-9)
            semis = 12 * np.log2(bins * SR / size / 440)
            acc += (b[peak] * np.exp(2j * np.pi * semis)).sum()
    return round(float(np.angle(acc) / (2 * np.pi) * 100), 1) if acc else 0.0


def chroma(x: np.ndarray, lo: float = 55, hi: float = 2000, cents: float = 0.0) -> np.ndarray:
    """Croma (frames, 12) con un banco logarítmico de semitonos, corrido a la afinación de la grabación."""
    n_fft = 4096
    S = _stft_mag(x, n_fft) ** 2
    freqs = np.fft.rfftfreq(n_fft, 1 / SR)
    midi = 69 + 12 * np.log2(np.maximum(freqs, 1) / 440) - cents / 100
    W = np.zeros((len(freqs), 12), np.float32)
    lo_m, hi_m = 69 + 12 * np.log2(lo / 440), 69 + 12 * np.log2(hi / 440)
    for m in range(int(np.ceil(lo_m)), int(hi_m)):
        w = np.exp(-0.5 * ((midi - m) / 0.35) ** 2)
        W[:, m % 12] += w
    C = np.log1p(1000 * (S @ W))
    return C


def sync(C: np.ndarray, beats: np.ndarray, sub: int = 2) -> tuple[np.ndarray, np.ndarray]:
    """Croma promedio de cada medio pulso -> (n, 12) y los tiempos de inicio."""
    fps = SR / HOP
    edges = [beats[0]]
    for a, b in zip(beats, beats[1:]):
        edges += [a + (b - a) * k / sub for k in range(1, sub)] + [b]
    edges = np.array(edges)
    # un cuadro (46 ms) antes: la ventana ya ve el acorde que viene un rato antes de que suene
    fr = np.clip(np.round(edges * fps).astype(int) - 1, 0, len(C) - 1)
    out = np.array([np.median(C[a:max(b, a + 1)], axis=0) for a, b in zip(fr, fr[1:])])
    return out, edges[:-1]


def templates(vocab: list[str]) -> np.ndarray:
    T = np.zeros((len(vocab), 12), np.float32)
    for i, sym in enumerate(vocab):
        p = K.parse(sym)
        if not p:
            continue
        r, q, b = p
        for j, iv in enumerate(K.QUALITY[q][:4]):
            T[i, (r + iv) % 12] = 1.0 if j < 3 else 0.6
        T[i, r] += 0.4
    T -= T.mean(1, keepdims=True)
    return T / (np.linalg.norm(T, axis=1, keepdims=True) + 1e-9)


def viterbi(obs: np.ndarray, stay: float, off: float = 0.0) -> np.ndarray:
    """obs: (n, k) log-verosimilitud. Cambiar de acorde cuesta `stay`, y `off` más en las filas impares."""
    n, k = obs.shape
    score = obs[0].copy()
    back = np.zeros((n, k), int)
    for t in range(1, n):
        best = int(np.argmax(score))
        moved = score[best] - stay - (off if t % 2 else 0)
        keep = score >= moved
        back[t] = np.where(keep, np.arange(k), best)
        score = np.where(keep, score, moved) + obs[t]
    path = [int(np.argmax(score))]
    for t in range(n - 1, 0, -1):
        path.append(back[t, path[-1]])
    return np.array(path[::-1])


def _norm_rows(C: np.ndarray) -> np.ndarray:
    C = C - C.mean(1, keepdims=True)
    return C / (np.linalg.norm(C, axis=1, keepdims=True) + 1e-9)


def detect(feat: np.ndarray, vocab: list[str], stay: float = 1.6, bias: np.ndarray | None = None) -> tuple[np.ndarray, float]:
    T = templates(vocab)
    sim = _norm_rows(feat) @ T.T  # (n, k) coseno -1..1
    if bias is not None:
        sim = sim + bias
    obs = 4.0 * sim
    path = viterbi(obs, stay, 0.5)  # hay dos filas por pulso: en el contratiempo se cambia menos
    return path, float(sim[np.arange(len(path)), path].mean())


def generic_vocab() -> list[str]:
    return [K.SHARP[r] + q for r in range(12) for q in ("", "m", "7")]


def estimate_key(total: np.ndarray) -> tuple[int, bool]:
    maj = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
    mi = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
    best, out = -9.0, (0, False)
    for r in range(12):
        for prof, minor in ((maj, False), (mi, True)):
            c = np.corrcoef(np.roll(prof, r), total)[0, 1]
            if c > best:
                best, out = c, (r, minor)
    return out


# ================================================================ juntar
def _sheet_vocab(sheet: dict) -> list[str]:
    seen: dict[str, int] = {}
    for sym in _chords_in(sheet):
        p = K.parse(sym)
        if p:
            key = K.name(p[0], p[1], p[2])
            seen[key] = seen.get(key, 0) + 1
    return list(seen)


# las partes que se cantan. Las demás (intro, solo, interludio, riff...), si traen acordes propios, van donde termina lo
# cantado y no pegadas al renglón que sigue
SUNG = re.compile(r"(?i)verse|verso|estrofa|chorus|coro|estribillo|refrain|bridge|puente")


def _place_sheet(sheet: dict, lines: list[dict], bars: list[float], end: float) -> None:
    """Le pone tiempo a cada renglón cantado del cifrado comparándolo con la letra sincronizada (en orden), y después
    a lo que queda entre medio: las partes y los renglones que se tocan sin cantar."""
    rows = sheet["lines"]
    sung = [i for i, ln in enumerate(rows) if ln["kind"] in ("sung", "lyric", "mixed")]
    if not sung or not lines:
        return
    A = [norm(rows[i]["text"]) for i in sung]
    B = [norm(ln["text"]) for ln in lines]
    n, m = len(A), len(B)
    sim = np.array([[difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0 for b in B] for a in A])
    # alineación monótona (como diff): cada renglón del cifrado va con una línea de la letra o con ninguna
    D = np.zeros((n + 1, m + 1))
    P = np.zeros((n + 1, m + 1), int)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            opts = (D[i - 1, j - 1] + sim[i - 1, j - 1] - 0.45, D[i - 1, j], D[i, j - 1])
            k = int(np.argmax(opts))
            D[i, j], P[i, j] = opts[k], k
    i, j = n, m
    found: list[int] = []
    while i > 0 and j > 0:
        if P[i, j] == 0:
            if sim[i - 1, j - 1] >= 0.45:
                rows[sung[i - 1]]["t"] = round(float(lines[j - 1]["start"]), 2)
                rows[sung[i - 1]]["e"] = round(float(lines[j - 1]["end"]), 2)
                found.insert(0, sung[i - 1])
            i, j = i - 1, j - 1
        elif P[i, j] == 1:
            i -= 1
        else:
            j -= 1
    if not found:
        for ln in rows:
            ln["t"] = 0.0
        return
    # cuánto dura un renglón: lo que tardan los cantados que van seguidos
    steps = [rows[b]["t"] - rows[a]["t"] for a, b in zip(found, found[1:]) if b == a + 1]
    each = float(np.clip(np.median(steps), 2, 15)) if steps else 4.0
    for a, b in zip([-1, *found], [*found, len(rows)]):
        t0 = rows[a]["t"] if a >= 0 else 0.0
        _fill(rows[a + 1: b], t0, rows[a]["e"] if a >= 0 else 0.0, rows[b]["t"] if b < len(rows) else None, bars, end, each)


def _fill(rows: list[dict], t0: float, done: float, nxt: float | None, bars: list[float], end: float,
          each: float) -> None:
    """Los renglones entre dos cantados. t0 y done: cuándo empieza y termina el de antes; nxt: cuándo empieza el que
    sigue (None = no hay más). Una parte que se canta arranca en el compás de su primer renglón; un solo o un intro,
    donde termina lo cantado."""
    if not rows:
        return
    stop = nxt if nxt is not None else max(end, done)

    def near(t: float) -> float:  # el compás más cercano; antes, si ese ya pisa el renglón que sigue
        c = [x for x in bars if t0 < x <= stop + 0.05 and abs(x - t) < 3] if bars else []
        return min(c, key=lambda x: abs(x - t)) if c else t

    heads = [i for i, ln in enumerate(rows) if ln["kind"] == "section"]
    body = [ln["kind"] not in ("section", "blank") for ln in rows]
    cut, lead = len(rows), stop
    if nxt is not None and heads:
        h, own = heads[-1], sum(body[heads[-1]:])
        if not own or SUNG.search(rows[h]["text"]):
            before = [x for x in bars if t0 < x <= nxt - own * each + 0.05]
            lead = before[-1] if before and before[-1] > nxt - own * each - 4 else nxt - own * each
            cut, lead = h, min(nxt, max(lead, done if own else t0 + 0.05))
    # lo de antes de esa parte se reparte según cuántos acordes trae cada renglón (contando los "x4")
    size = [0.0] * len(rows)
    for i, ln in enumerate(rows):
        if body[i]:
            times = re.search(r"(?i)x\s?(\d+)|(\d+)\s?x\b", ln["text"])
            size[i] = max(1, len(ln.get("chords", []))) * min(8, max(1, int(next(filter(None, times.groups()))) if times else 1))
    for x, y, lo, hi in ((0, cut, min(done, lead), lead), (cut, len(rows), lead, stop)):
        total, at = sum(size[x:y]), 0.0
        for i in range(x, y):
            raw = lo + (hi - lo) * (at / total if total else 0)
            rows[i]["t"] = raw if (x == cut and i == x) or raw <= 0 else near(raw)
            at += size[i]
    last = t0
    for ln in rows:  # siempre hacia adelante: la pantalla los busca por orden
        last = ln["t"] = round(min(stop, max(last, ln["t"])), 2)


def stored_sheet(data: dict) -> dict | None:
    """El cifrado que ya está en acordes.json, para volver a ubicarlo sin internet (está en el tono en que suena)."""
    sh = data.get("sheet")
    if not sh or not sh.get("lines"):
        return None
    return {"lines": [{k: v for k, v in ln.items() if k not in ("t", "e")} for ln in sh["lines"]],
            "capo": sh.get("capo", 0), "shift": sh.get("shift", 0), "source": data.get("source"), "ours": True}


def again(folder: Path, old: dict, lyrics: list[dict] | None = None) -> dict:
    """Rehace un análisis viejo con la forma de medir de ahora: el mismo cifrado y sin internet."""
    return analyze(folder, "", "", lyrics, stored_sheet(old), online=False, hint=float(old.get("bpm") or 0))


def _add(xs: list[np.ndarray]) -> np.ndarray:
    n = min(len(x) for x in xs)
    return sum(x[:n] for x in xs)


def analyze(folder: Path, artist: str, track: str, lyrics: list[dict] | None = None, sheet: dict | None = None,
            online: bool = True, hint: float = 0.0) -> dict:
    """hint: el tempo que ya tenía el tema, si se está rehaciendo."""
    stems = folder / "stems"
    drums_p = stems / "drums.flac"
    band = [p for p in (stems / "bass.flac", stems / "other.flac") if p.exists()]
    if not band:
        band = [p for p in (stems / "instrumental.flac",) if p.exists()]
    if not band:
        raise RuntimeError("Faltan las pistas del tema")
    if sheet is None and online:
        sheet = find_sheet(artist, track)

    # ---- pulso
    tracks = {p.stem: _mono(p) for p in band}
    mix = _add(list(tracks.values()))
    env = pulse_env(_mono(drums_p) if drums_p.exists() else None, mix)
    bpm, beats = beats_of(env, hint)
    if len(beats) < 8:
        raise RuntimeError("No se encontró el pulso del tema")

    # ---- croma: el bajo pesa más en la fundamental; el resto, en la armonía
    cents = tuning(list(tracks.values()))
    harm = None
    bass_c = None
    for name, x in tracks.items():
        if name == "bass":
            bass_c = chroma(x, 40, 300, cents)
        else:
            harm = chroma(x, 80, 2000, cents)
    if harm is None:
        harm = bass_c
    n = min(len(harm), len(bass_c)) if bass_c is not None else len(harm)
    feat = _norm_rows(harm[:n]) + (0.55 * _norm_rows(bass_c[:n]) if bass_c is not None else 0)
    F, starts = sync(feat, beats)
    energy = np.array([np.abs(r).sum() for r in F])

    # ---- qué acordes: los del cifrado (en su tono real) o una lista genérica
    shift, vocab, conf = 0, generic_vocab(), 0.0
    sheet_vocab = _sheet_vocab(sheet) if sheet else []
    if sheet and sheet.get("ours") and sheet_vocab:  # ya se comprobó cuando se bajó
        vocab, shift = sheet_vocab, 0
        path, conf = detect(F, vocab)
    elif len(sheet_vocab) >= 2:
        best = None
        for s in range(12):
            v = [K.transpose(c, s) for c in sheet_vocab]
            path, c = detect(F, v)
            if best is None or c > best[0]:
                best = (c, s, v, path)
        c, s, v, path = best
        generic_path, gc = detect(F, generic_vocab())
        if c >= gc - 0.06:  # el cifrado explica el audio casi tan bien como cualquier acorde: se le cree
            shift, vocab, conf = s, v, c
        else:
            log.info("El cifrado no coincide con el audio (%.2f contra %.2f): se detecta solo", c, gc)
            sheet = None
            path, conf = generic_path, gc
    else:
        path, conf = detect(F, vocab)

    # ---- segmentos
    total = len(env) * DT
    segs: list[dict] = []
    quiet = energy < np.percentile(energy, 8) * 0.6
    for i, k in enumerate(path):
        sym = "N" if quiet[i] else vocab[k]
        t0 = float(starts[i])
        if segs and segs[-1]["n"] == sym:
            continue
        if segs:
            segs[-1]["e"] = round(t0, 2)
        segs.append({"t": round(t0, 2), "e": 0.0, "n": sym})
    if segs:
        segs[-1]["e"] = round(min(total, float(beats[-1]) + 1), 2)
    segs = [s for s in segs if s["n"] != "N" or s["e"] - s["t"] > 1.5]
    # un acorde de medio pulso entre dos iguales es ruido
    out: list[dict] = []
    for s in segs:
        if out and s["e"] - s["t"] < 0.6 * 60 / bpm and len(out) and out[-1]["n"] != "N":
            out[-1]["e"] = s["e"]
            continue
        if out and out[-1]["n"] == s["n"]:
            out[-1]["e"] = s["e"]
            continue
        out.append(dict(s))
    segs = out

    # ---- compás: el 1 es donde más cambian los acordes
    beat_idx = {round(float(b), 2): i for i, b in enumerate(beats)}
    changes = [beat_idx.get(s["t"]) for s in segs]
    votes = [sum(1 for c in changes if c is not None and (c - p) % 4 == 0) for p in range(4)]
    downbeat = int(np.argmax(votes))

    key_root, minor = estimate_key(feat.mean(0) - feat.mean(0).min())
    data: dict[str, Any] = {
        "version": VERSION, "bpm": real_bpm([float(b) for b in beats], bpm), "beats": [round(float(b), 3) for b in beats], "downbeat": downbeat,
        "key": K.key_name(key_root, minor), "cents": cents, "chords": segs, "confidence": round(conf, 3),
        "source": None, "sheet": None,
    }
    if sheet:
        _place_sheet(sheet, lyrics or [], bars(data), segs[-1]["e"] if segs else total)
        # el cifrado se guarda en el tono en que SUENA (si estaba escrito con cejilla o en otro tono, se corrige)
        flats = K.uses_flats(key_root, minor)
        for ln in sheet["lines"]:
            for c in ln.get("chords", []):
                c["n"] = K.transpose(c["n"], shift, flats)
        data["sheet"] = {"lines": sheet["lines"], "capo": sheet.get("capo", 0),
                         "shift": sheet.get("shift", 0) if sheet.get("ours") else shift}
        data["source"] = sheet.get("source")
        if any("b" in s["n"][1:3] for s in segs) != flats:
            for s in segs:
                if s["n"] != "N":
                    s["n"] = K.transpose(s["n"], 0, flats)
    return data


def bars(data: dict) -> list[float]:
    """El comienzo de cada compás (para el metrónomo y la batería)."""
    b, d = data.get("beats") or [], data.get("downbeat", 0)
    return b[d::data.get("meter", 4)]


# ================================================================ lo que corrigió el músico, al rehacer un análisis
def move_edits(ed: dict, old: dict, new: dict) -> dict:
    """Las correcciones guardadas sobre el análisis `old`, llevadas a `new`. Al medir mejor los tiempos se corren (los
    acordes, hasta un pulso entero) y cada corrección tiene que seguir en el acorde y en el 1 donde la pusieron: lo que
    el músico ya miró vale más que lo que diga el análisis, así que `new` también se acomoda a eso."""
    ed = clean_edits(ed)
    if not (ed and old.get("beats") and new.get("beats") and old.get("bpm") and new.get("bpm")):
        return ed
    out = dict(ed)

    def votes(data: dict, beats: list[float], n: int) -> int:
        """En qué lugar del compás (de n) cae, dentro de `beats`, el 1 de `data`."""
        b = np.array(beats)
        ones = data["beats"][data["downbeat"]:: data.get("meter", 4)]
        return int(np.bincount([int(np.abs(b - t).argmin()) % n for t in ones], minlength=n).argmax()) if ones else 0

    if {"meter", "shift", "pulse"} & set(ed):
        before = apply_edits(old, ed)
        new["downbeat"] = votes(old, new["beats"], 4)
        out["pulse"] = min((0.5, 1, 2), key=lambda p: abs(np.log2(before["bpm"] / new["bpm"] / p)))
        out.pop("shift", None)
        now = apply_edits(new, out)  # sin correr el 1: se busca cuánto hay que correrlo para que caiga donde estaba
        out["shift"] = votes(before, now["beats"], now.get("meter", 4)) - now["downbeat"]
    if ed.get("at"):
        was, beats = old.get("chords") or [], np.array(new["beats"])
        name = lambda x: K.parse(x["n"]) or x["n"]  # noqa: E731
        beat = 60 / max(40.0, float(new["bpm"]))
        # cuánto se corrieron en este tema los acordes que siguen siendo los mismos
        gaps = [min((b["t"] - a["t"] for b in new["chords"] if name(b) == name(a)), key=abs, default=99) for a in was]
        lag = float(np.median([g for g in gaps if abs(g) < 1.5 * beat] or [0.0]))

        def mine(x: dict) -> dict | None:  # el acorde viejo que corrige x: el mismo criterio que apply_edits
            i = min(range(len(was)), key=lambda k: abs(was[k]["t"] - x["t"]), default=-1)
            if i >= 0 and abs(was[i]["t"] - x["t"]) > 0.35:
                return next((w for w in was if w["t"] <= x["t"] < w["e"]), None)
            return was[i] if i >= 0 else None

        def here(w: dict) -> dict | None:
            same = [b for b in new["chords"] if name(b) == name(w) and abs(b["t"] - w["t"] - lag) < 1.25 * beat]
            return min(same, key=lambda b: abs(b["t"] - w["t"] - lag), default=None)

        olds = [(x, w) for x in ed["at"] if (w := mine(x))]
        for _, w in olds:
            if not here(w):  # el análisis nuevo ya no ve ese acorde: se vuelve a poner donde estaba
                i = int(np.abs(beats - w["t"] - lag).argmin())
                j = max(i + 1, int(np.abs(beats - w["e"] - lag).argmin()))
                a, b = round(float(beats[i]), 2), round(float(beats[j]) if j < len(beats) else beats[i] + beat, 2)
                cut = [{**c, "e": min(c["e"], a)} for c in new["chords"] if c["t"] < a]
                rest = [{**c, "t": max(c["t"], b)} for c in new["chords"] if c["e"] > b]
                new["chords"] = [*cut, {"t": a, "e": b, "n": w["n"]}, *rest]
        out["at"] = [{"t": h["t"], "n": x["n"]} for x, w in olds if (h := here(w))]
    return clean_edits(out)


def move_loops(loops: list[dict], old: dict, new: dict) -> list[dict]:
    """Las partes guardadas para repetir se marcaron sobre un pulso: siguen sobre ese mismo pulso."""
    was, now = np.array(old.get("beats") or [0.0]), np.array(new.get("beats") or [0.0])  # sin pulso no se mueve nada

    def move(t: float) -> float:
        near = float(now[np.abs(now - t).argmin()])
        return round(near, 2) if np.abs(was - t).min() < 0.02 and abs(near - t) < 0.12 else t

    return [{**x, "a": move(float(x["a"])), "b": move(float(x["b"]))} for x in loops]
