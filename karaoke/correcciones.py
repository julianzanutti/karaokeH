"""Lo que el músico corrige de un tema: el compás, dónde cae el 1, el pulso y los acordes.

Va en un archivo aparte (mis_acordes.json): el análisis no se toca y, si se vuelven a sacar los acordes, las
correcciones quedan. Sin librerías pesadas: lo usa la pantalla cada vez que abre un tema.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import teoria as K

EDITS = "mis_acordes.json"
METERS = (2, 3, 4, 5, 6, 7)


def read_json(p: Path) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def clean_edits(ed: Any) -> dict[str, Any]:
    """Las correcciones, validadas (llegan de la pantalla): compás, dónde va el 1, pulso mitad o doble y acordes."""
    ed = ed if isinstance(ed, dict) else {}
    out: dict[str, Any] = {}
    if ed.get("meter") in METERS and ed["meter"] != 4:
        out["meter"] = int(ed["meter"])
    if ed.get("pulse") in (0.5, 2):
        out["pulse"] = ed["pulse"]
    shift = ed.get("shift")
    if isinstance(shift, (int, float)) and not isinstance(shift, bool) and shift == shift and abs(shift) < 1000:
        shift = int(shift) % out.get("meter", 4)
        if shift:
            out["shift"] = shift
    every = ed.get("all") if isinstance(ed.get("all"), dict) else {}
    every = {str(a): str(b) for a, b in list(every.items())[:200] if K.is_chord(str(a)) and K.is_chord(str(b))}
    if every:
        out["all"] = every
    at = []
    for x in (ed.get("at") if isinstance(ed.get("at"), list) else [])[:2000]:
        if isinstance(x, dict) and isinstance(x.get("t"), (int, float)) and 0 <= x["t"] < 36000 \
                and (x.get("n") == "N" or K.is_chord(str(x.get("n") or ""))):
            at.append({"t": round(float(x["t"]), 2), "n": str(x["n"])})
    if at:
        out["at"] = sorted(at, key=lambda x: x["t"])
    return out


def apply_edits(data: dict | None, ed: dict | None) -> dict | None:
    """acordes.json con las correcciones del músico puestas encima (no toca el original)."""
    if not data:
        return data
    ed = clean_edits(ed)
    if not ed:
        return data
    out = dict(data)
    beats, down, meter = list(data.get("beats") or []), int(data.get("downbeat") or 0), ed.get("meter", 4)
    pulse = ed.get("pulse", 1)
    if pulse == 2 and len(beats) > 1:
        half = [round((a + b) / 2, 3) for a, b in zip(beats, beats[1:])]
        beats = [x for p in zip(beats, half) for x in p] + beats[-1:]
        down *= 2
    elif pulse == 0.5:
        beats, down = beats[down % 2::2], down // 2
    out.update(beats=beats, meter=meter, downbeat=(down + ed.get("shift", 0)) % meter,
               bpm=round(float(data.get("bpm") or 0) * pulse, 2))

    every = {K.parse(a): b for a, b in ed.get("all", {}).items()}

    def fix(n: str) -> str:
        return every.get(K.parse(n), n) if n != "N" else n

    segs = [{**s, "n": fix(s["n"])} for s in data.get("chords") or []]
    for x in ed.get("at", []):  # el que empieza ahí; si al volver a analizar se corrió, el que esté sonando
        i = min(range(len(segs)), key=lambda k: abs(segs[k]["t"] - x["t"]), default=-1)
        if i >= 0 and abs(segs[i]["t"] - x["t"]) > 0.35:
            i = next((k for k, s in enumerate(segs) if s["t"] <= x["t"] < s["e"]), -1)
        if i >= 0:
            segs[i]["n"] = x["n"]
    out["chords"] = segs
    if data.get("sheet"):
        out["sheet"] = {**data["sheet"], "lines": [
            {**ln, "chords": [{**c, "n": fix(c["n"]), "w": c.get("w", len(c["n"]))} for c in ln["chords"]]}
            if ln.get("chords") else ln for ln in data["sheet"].get("lines") or []]}
    return out


def real_bpm(beats: list[float], bpm: float) -> float:
    """El tempo medido en los pulsos ya ubicados (la recta que mejor los sigue). El que sale de la búsqueda viene
    redondeado al paso del análisis: en un tema real daba 127,3 cuando iba a 125, y con ese error la grilla de un DAW
    se corría 4 segundos al final."""
    n = len(beats)
    if n < 24:
        return bpm
    mk, mb = (n - 1) / 2, sum(beats) / n
    per = sum((k - mk) * (b - mb) for k, b in enumerate(beats)) / (n * (n * n - 1) / 12)
    return round(60 / per, 2) if per > 0 and abs(60 / per / bpm - 1) < 0.08 else bpm


def load(folder: Path) -> dict | None:
    """Los acordes de un tema como los ve el músico: los sacados del audio o el cifrado, con sus correcciones."""
    data = read_json(folder / "acordes.json")
    if data and data.get("bpm"):
        data["bpm"] = real_bpm(data.get("beats") or [], float(data["bpm"]))
    return apply_edits(data, read_json(folder / EDITS))


def read_edits(folder: Path) -> dict:
    return clean_edits(read_json(folder / EDITS))


def replace(raw: dict, ed: dict, t: float, new: str, everywhere: bool) -> dict:
    """Las correcciones con un acorde más. t = dónde empieza el que se corrige; everywhere = todos los que hoy se ven
    con ese mismo nombre. new va en el tono original del tema."""
    now = (apply_edits(raw, ed) or {}).get("chords") or []
    base = raw.get("chords") or []
    i = next((k for k, s in enumerate(now) if abs(s["t"] - t) < 0.02), -1)
    if i < 0:
        return ed
    out = {**ed, "all": dict(ed.get("all", {})), "at": [dict(x) for x in ed.get("at", [])]}
    old = K.parse(now[i]["n"])
    if everywhere and old:
        for b, s in zip(base, now):
            if K.parse(s["n"]) == old and b["n"] != "N":
                out["all"][b["n"]] = new
        for x in out["at"]:
            if K.parse(x["n"]) == old:
                x["n"] = new
    else:
        out["at"] = [x for x in out["at"] if abs(x["t"] - now[i]["t"]) > 0.02] + [{"t": now[i]["t"], "n": new}]
    return clean_edits(out)
