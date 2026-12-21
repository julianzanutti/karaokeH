"""Acordes de un tema, para ensayar con un instrumento.

1. Cifrado de internet: Ultimate Guitar (el más votado) o LaCuerda. Trae los acordes sobre la letra y las partes.
2. Audio: con la batería separada se sacan el pulso y los compases; con el bajo y el resto, el croma de cada pulso.
3. Se juntan: el cifrado dice QUÉ acordes tiene el tema (y en qué tono está escrito, con o sin cejilla); el audio dice
   CUÁNDO suena cada uno. Sin cifrado se detectan solo del audio (mayores, menores y séptimas).
4. Las líneas del cifrado se ubican en el tiempo comparándolas con la letra sincronizada.

Resultado: acordes.json en la carpeta del tema. Todo en numpy, en el procesador: ~2 s por tema.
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
from .correcciones import real_bpm
from .lyrics import norm

log = logging.getLogger("karaoke.acordes")
VERSION = 2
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


def _stft_mag(x: np.ndarray, n_fft: int) -> np.ndarray:
    win = np.hanning(n_fft).astype(np.float32)
    n = 1 + max(0, len(x) - n_fft) // HOP
    idx = np.arange(n_fft)[None, :] + HOP * np.arange(n)[:, None]
    frames = x[idx] * win
    return np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32)  # (frames, bins)


def onset_env(drums: np.ndarray) -> np.ndarray:
    S = np.log1p(100 * _stft_mag(drums, 1024))
    flux = np.maximum(0, np.diff(S, axis=0)).sum(1)
    flux = np.concatenate([[0], flux])
    flux -= np.convolve(flux, np.ones(16) / 16, "same")
    flux = np.maximum(flux, 0)
    return flux / (flux.std() + 1e-9)


def beats_of(env: np.ndarray) -> tuple[float, np.ndarray]:
    """Tempo (pulsos por minuto) y momento de cada pulso (s), con programación dinámica (Ellis 2007)."""
    fps = SR / HOP
    ac = np.correlate(env, env, "full")[len(env) - 1:]
    lags = np.arange(len(ac))
    bpm_of = 60 * fps / np.maximum(lags, 1)
    ok = (bpm_of >= 60) & (bpm_of <= 200)
    weight = np.exp(-0.5 * (np.log2(bpm_of / 115) / 0.9) ** 2)  # se prefieren tempos de canción
    score = np.where(ok, ac * weight, 0)
    lag = int(np.argmax(score))
    # refinado: el pico exacto con interpolación
    if 1 <= lag < len(ac) - 1:
        a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
        lag_f = lag + 0.5 * (a - c) / (a - 2 * b + c + 1e-9)
    else:
        lag_f = float(lag)
    period = lag_f
    n = len(env)
    best = np.zeros(n)
    back = -np.ones(n, int)
    lo, hi = int(round(period * 0.5)), int(round(period * 2))
    offs = np.arange(-hi, -lo + 1)
    pen = -100 * (np.log(-offs / period) ** 2)
    for t in range(n):
        cand = t + offs
        valid = cand >= 0
        if valid.any():
            sc = best[cand[valid]] + pen[valid]
            j = int(np.argmax(sc))
            best[t] = env[t] + sc[j]
            back[t] = cand[valid][j]
        else:
            best[t] = env[t]
    t = int(np.argmax(best[-int(period * 2):])) + n - int(period * 2)
    path = []
    while t >= 0:
        path.append(t)
        t = back[t]
    beats = np.array(path[::-1], float) / fps
    return round(60 * fps / period, 1), beats


def chroma(x: np.ndarray, lo: float = 55, hi: float = 2000) -> np.ndarray:
    """Croma (frames, 12) con un banco logarítmico de semitonos."""
    n_fft = 4096
    S = _stft_mag(x, n_fft) ** 2
    freqs = np.fft.rfftfreq(n_fft, 1 / SR)
    midi = 69 + 12 * np.log2(np.maximum(freqs, 1) / 440)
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
    fr = np.clip((edges * fps).astype(int), 0, len(C) - 1)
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


def viterbi(obs: np.ndarray, stay: float) -> np.ndarray:
    """obs: (n, k) log-verosimilitud. Cambiar de acorde cuesta `stay`."""
    n, k = obs.shape
    score = obs[0].copy()
    back = np.zeros((n, k), int)
    for t in range(1, n):
        best = int(np.argmax(score))
        moved = score[best] - stay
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
    path = viterbi(obs, stay)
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


def _place_sheet(sheet: dict, lines: list[dict], segs: list[dict]) -> None:
    """Le pone tiempo a cada renglón cantado del cifrado comparándolo con la letra sincronizada (en orden)."""
    sung = [i for i, ln in enumerate(sheet["lines"]) if ln["kind"] in ("sung", "lyric", "mixed")]
    if not sung or not lines:
        return
    A = [norm(sheet["lines"][i]["text"]) for i in sung]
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
    while i > 0 and j > 0:
        if P[i, j] == 0:
            if sim[i - 1, j - 1] >= 0.45:
                sheet["lines"][sung[i - 1]]["t"] = round(float(lines[j - 1]["start"]), 2)
                sheet["lines"][sung[i - 1]]["e"] = round(float(lines[j - 1]["end"]), 2)
            i, j = i - 1, j - 1
        elif P[i, j] == 1:
            i -= 1
        else:
            j -= 1
    # los renglones sin letra (partes, intro, solos) van cuando termina el renglón cantado anterior
    last = 0.0
    for ln in sheet["lines"]:
        if "t" in ln:
            last = ln.get("e", ln["t"])
        else:
            ln["t"] = round(last, 2)


def analyze(folder: Path, artist: str, track: str, lyrics: list[dict] | None = None, sheet: dict | None = None,
            online: bool = True) -> dict:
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
    if drums_p.exists():
        env = onset_env(_mono(drums_p))
    else:
        env = onset_env(sum(_mono(p) for p in band))
    bpm, beats = beats_of(env)
    if len(beats) < 8:
        raise RuntimeError("No se encontró el pulso del tema")

    # ---- croma: el bajo pesa más en la fundamental; el resto, en la armonía
    harm = None
    bass_c = None
    for p in band:
        x = _mono(p)
        if p.stem == "bass":
            bass_c = chroma(x, 40, 300)
        else:
            harm = chroma(x, 80, 2000)
    if harm is None:
        harm = bass_c
    n = min(len(harm), len(bass_c)) if bass_c is not None else len(harm)
    feat = _norm_rows(harm[:n]) + (0.55 * _norm_rows(bass_c[:n]) if bass_c is not None else 0)
    F, starts = sync(feat, beats)
    energy = np.array([np.abs(r).sum() for r in F])

    # ---- qué acordes: los del cifrado (en su tono real) o una lista genérica
    shift, vocab, conf = 0, generic_vocab(), 0.0
    sheet_vocab = _sheet_vocab(sheet) if sheet else []
    if len(sheet_vocab) >= 2:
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
    total = float(len(env) * HOP / SR)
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
        "key": K.key_name(key_root, minor), "chords": segs, "confidence": round(conf, 3),
        "source": None, "sheet": None,
    }
    if sheet:
        _place_sheet(sheet, lyrics or [], segs)
        # el cifrado se guarda en el tono en que SUENA (si estaba escrito con cejilla o en otro tono, se corrige)
        flats = K.uses_flats(key_root, minor)
        for ln in sheet["lines"]:
            for c in ln.get("chords", []):
                c["n"] = K.transpose(c["n"], shift, flats)
        data["sheet"] = {"lines": sheet["lines"], "capo": sheet.get("capo", 0), "shift": shift}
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
