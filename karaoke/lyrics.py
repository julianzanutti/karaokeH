"""Letras: búsqueda en LRCLIB (gratis, sin clave) y parseo de LRC.

Formato interno (lyrics.json):
{"source": "lrclib-synced" | "lrclib-plain+whisper" | "whisper", "language": "es",
 "lines": [{"start": 12.3, "end": 15.0, "text": "...", "words": [{"w": "hola", "start": 12.3, "end": 12.7}]}]}
"""
from __future__ import annotations

import re
import time
import unicodedata
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # tarda 0,3 s en cargar y la pantalla, que usa norm(), no lo necesita
    import httpx

LRCLIB = "https://lrclib.net/api"
USER_AGENT = "KaraokeH/3.0"
TS = re.compile(r"\[(\d{1,3}):(\d{1,2}(?:[.:]\d{1,3})?)\]")
AGAIN = 2.5  # segundos antes de volver a preguntar si LRCLIB no contestó
BUDGET = 40.0  # pasado este tiempo no se hacen más preguntas (el tema está esperando la letra)


class LyricsDown(RuntimeError):
    """No se pudo preguntar (sin internet, o LRCLIB caído): no es lo mismo que "este tema no tiene letra"."""


def parse_lrc(text: str) -> list[dict[str, Any]]:
    """Convierte LRC en líneas con inicio. Soporta varias marcas por línea y descarta etiquetas [ar:] etc."""
    out = []
    for raw in text.splitlines():
        stamps = TS.findall(raw)
        if not stamps:
            continue
        lyric = TS.sub("", raw).strip()
        lyric = re.sub(r"<\d{1,3}:\d{2}(?:\.\d+)?>", "", lyric).strip()  # LRC extendido palabra a palabra
        for m, s in stamps:
            out.append({"start": int(m) * 60 + float(s.replace(":", ".")), "text": lyric})
    out.sort(key=lambda x: x["start"])
    return out


def plain_lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not re.fullmatch(r"\[.*\]", ln.strip())]


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9 ]+", "", re.sub(r"[\s\-_/]+", " ", s)).strip()


def _score(cand: dict[str, Any], artist: str, track: str, duration: float) -> float:
    sc = 0.0
    if cand.get("syncedLyrics"):
        sc += 3
    elif cand.get("plainLyrics"):
        sc += 1
    if cand.get("instrumental"):
        sc -= 10
    if duration and cand.get("duration"):
        diff = abs(float(cand["duration"]) - duration)
        sc += 3 if diff <= 3 else 1.5 if diff <= 10 else -1 if diff <= 40 else -4
    na, nt = norm(artist), norm(track)
    ca, ct = norm(cand.get("artistName") or ""), norm(cand.get("trackName") or "")
    if nt and (nt == ct):
        sc += 3
    elif nt and (nt in ct or ct in nt):
        sc += 1.5
    else:
        sc -= 2
    if na and (na in ca or ca in na):
        sc += 2
    return sc


def _ask(client: httpx.Client, q: dict[str, str]) -> list[dict[str, Any]] | None:
    """Una pregunta a LRCLIB. None = no contestó (caído, demasiados pedidos, o un wifi que devuelve su propia página)."""
    import httpx

    try:
        r = client.get(f"{LRCLIB}/search", params=q)
        if r.status_code == 429 or r.status_code >= 500:
            return None
        got = r.json() if r.status_code == 200 else []
    except (httpx.HTTPError, ValueError):
        return None
    return [c for c in got if isinstance(c, dict)] if isinstance(got, list) else []


def search_lrclib(artist: str, track: str, duration: float = 0, client: httpx.Client | None = None
                  ) -> dict[str, Any] | None:
    """Devuelve el mejor candidato de LRCLIB o None si no la tiene. Si quedó alguna pregunta sin contestar y no apareció
    nada, LyricsDown: quien llama decide si sigue sin letra o deja la que había."""
    import httpx

    own = client is None
    end = time.monotonic() + BUDGET
    client = client or httpx.Client(timeout=20, headers={"User-Agent": USER_AGENT}, follow_redirects=True)
    try:
        cands: list[dict[str, Any]] = []
        queries = []
        if artist and track:
            queries.append({"track_name": track, "artist_name": artist})
        if track:
            queries.append({"q": f"{artist} {track}".strip()})
            queries.append({"track_name": track})

        def score(c: dict[str, Any]) -> float:
            return _score(c, artist, track, duration)

        for again in (False, True):
            if again:
                time.sleep(AGAIN)
            left = []  # lo que no contestó: se vuelve a preguntar una sola vez
            for q in queries:
                got = _ask(client, q) if time.monotonic() < end else None
                if got is None:
                    left.append(q)
                    continue
                cands += got
                if any(score(c) >= 8 for c in cands):
                    left = []
                    break
            best = max(cands, key=score, default=None)
            if best and score(best) >= 2:
                return best
            if not left:
                return None
            queries = left
        raise LyricsDown("No se pudo consultar las letras en internet")
    finally:
        if own:
            client.close()


def lines_from_lrclib(cand: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    """(líneas, sincronizada). Las líneas vacías del LRC marcan pausas y se descartan."""
    if cand.get("syncedLyrics"):
        lines = [ln for ln in parse_lrc(cand["syncedLyrics"]) if ln["text"]]
        if lines:
            return lines, True
    if cand.get("plainLyrics"):
        return [{"start": None, "text": t} for t in plain_lines(cand["plainLyrics"])], False
    return [], False


def split_words(text: str) -> list[str]:
    return [w for w in re.split(r"\s+", text.strip()) if w]


def fill_line_ends(lines: list[dict[str, Any]], song_end: float) -> None:
    """Pone fin a cada línea: el inicio de la siguiente (con tope por largo) y reparte las palabras sin tiempo."""
    for i, ln in enumerate(lines):
        nxt = lines[i + 1]["start"] if i + 1 < len(lines) else song_end
        words = ln.get("words") or [{"w": w} for w in split_words(ln["text"])]
        if ln.get("end") is None:
            est = ln["start"] + max(1.2, 0.33 * len(words) + 0.08 * len(ln["text"]))
            ln["end"] = round(min(nxt - 0.05, est) if nxt > ln["start"] else est, 3)
        ln["end"] = max(ln["end"], ln["start"] + 0.3)
        if not words or any("start" not in w for w in words):
            dist = distribute(ln["text"], ln["start"], ln["end"])
            ln["words"] = dist
        else:
            ln["words"] = words


def distribute(text: str, start: float, end: float) -> list[dict[str, Any]]:
    """Reparte las palabras de una línea según su largo (aprox. de sílabas)."""
    words = split_words(text)
    if not words:
        return []
    weights = [max(1, len(norm(w))) + 1.5 for w in words]
    total = sum(weights)
    t = start
    out = []
    for w, wt in zip(words, weights):
        d = (end - start) * wt / total
        out.append({"w": w, "start": round(t, 3), "end": round(t + d, 3)})
        t += d
    return out


COMMON = {
    "es": "que de la el en y no me te mi tu un una es se lo por con los las yo si para como pero esta del",
    "en": "the you and to it me my in of that is on your for be we all this so with but are just know dont im",
    "pt": "que nao eu voce de um uma meu minha pra com mais e o os as se em por ele ela quando tudo ser",
    "it": "che non di il la e un una mi ti sei per con come piu del io tu ma sono gli questo quando anche",
    "fr": "je tu le la les de et un une est pas que mon ma pour dans sur ce il elle nous vous des avec",
}


def guess_language(text: str) -> str:
    """Idioma de la letra por sus palabras más comunes (no hace falta un modelo para esto)."""
    ws = norm(text.replace("'", "")).split()
    if len(ws) < 12:
        return ""
    rate = {lang: sum(w in set(c.split()) for w in ws) / len(ws) for lang, c in COMMON.items()}
    best = max(rate, key=rate.get)
    return best if rate[best] > 0.12 else ""
