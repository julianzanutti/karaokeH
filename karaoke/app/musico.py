"""Ensayar con un instrumento: qué se escucha, qué se ve, acordes en pantalla, metrónomo y repetir una parte.

No toca la pantalla: el escenario le pregunta en cada cuadro qué acorde va, en qué pulso está y si hay que volver.
"""
from __future__ import annotations

import bisect
import re
from typing import Any

from .. import teoria as K

# Cada músico ensaya distinto: qué se baja de la mezcla, si arranca con metrónomo y qué se le explica. Lo que cada
# uno toca en un tema (tono, velocidad, cejilla, desde dónde, metrónomo) se recuerda por tema Y por instrumento: el
# cantante puede tenerlo un tono abajo y el guitarrista en el original sin pisarse.
INSTRUMENTS: dict[str, dict[str, Any]] = {
    "voz": {"label": "Voz", "icon": "🎤", "desc": "Karaoke: letra, notas y puntaje",
            "mix": None, "chords": False, "metro": False,
            "tip": "Cantante: la letra con la voz original de guía (bajala de a poco hasta sacarla) y el tono a tu medida. "
                   "Repetí la parte que te cuesta con L1/R1 o tocando la línea de tiempo."},
    "guitarra": {"label": "Guitarra", "icon": "🎸", "desc": "Acordes con su forma y el cifrado",
                 "mix": {"other": 0.25}, "chords": True, "metro": False,
                 "tip": "Guitarra: el acorde que va y el que viene con su forma, y el cifrado que avanza solo. Las guitarras "
                        "del tema quedan bajitas para que te escuches."},
    "piano": {"label": "Piano", "icon": "🎹", "desc": "Acordes en el teclado",
              "mix": {"other": 0.25}, "chords": True, "metro": False,
              "tip": "Teclado: cada acorde dibujado en el teclado, con el bajo a la izquierda. Los teclados y guitarras del "
                     "tema quedan bajitos."},
    "bajo": {"label": "Bajo", "icon": "🎚", "desc": "La fundamental de cada acorde, sin el bajo",
             "mix": {"bass": 0.0, "drums": 1.15}, "chords": True, "metro": False,
             "tip": "Bajo: sin el bajo original, con la fundamental de cada acorde y en qué traste, y la batería un poco "
                    "más adelante para engancharte con el bombo."},
    "bateria": {"label": "Batería", "icon": "🥁", "desc": "Pulso, compases y partes, sin la batería",
                "mix": {"drums": 0.0}, "chords": False, "metro": True,
                "tip": "Batería: sin la batería original, con el metrónomo pegado al pulso del tema, los compases contados y "
                       "las partes a la vista. Bajá la velocidad para sacar un corte y subila de a poco."},
}
STEMS = ("guide", "backing", "drums", "bass", "other")


def practice_mix(instrument: str, guide: float) -> dict[str, float]:
    """La mezcla para ensayar: la voz original se deja (para seguir el tema) y se baja lo que toca el músico."""
    m = {"guide": max(guide, 0.8), "backing": 1.0, "drums": 1.0, "bass": 1.0, "other": 1.0}
    m.update(INSTRUMENTS.get(instrument, {}).get("mix") or {})
    return m


SECTIONS = [  # las partes como las escriben en Ultimate Guitar -> en castellano
    (r"pre[- ]?chorus", "Pre estribillo"), (r"chorus|coro|estribillo", "Estribillo"), (r"verse|verso|estrofa", "Estrofa"),
    (r"intro", "Intro"), (r"outro|final|ending", "Final"), (r"bridge|puente", "Puente"), (r"interlude|interludio", "Interludio"),
    (r"instrumental", "Instrumental"), (r"solo", "Solo"), (r"riff", "Riff"), (r"break", "Corte"), (r"refrain", "Estribillo"),
]


def section_name(text: str) -> str:
    low = text.lower()
    for pat, es in SECTIONS:
        m = re.search(pat, low)
        if m:
            rest = re.sub(pat, "", low, count=1).strip(" :-")
            return es + (f" {rest}" if rest and len(rest) <= 3 else "")
    return text


class Chords:
    """Los acordes del tema como se muestran: transportados al tono elegido, con cejilla y en la notación elegida."""

    def __init__(self, data: dict | None, shift: int = 0, capo: int = 0, latin: bool = False):
        self.data = data or {}
        self.shift, self.capo, self.latin = shift, capo, latin
        key = K.parse(self.data.get("key") or "")
        root = ((key[0] if key else 0) + shift) % 12
        minor = bool(key and key[1] == "m")
        self.flats = K.uses_flats(root, minor)
        self.key = K.key_name(root, minor, latin) if key else ""
        self.segs = [{**s, "show": self.label(s["n"]), "shape": s["n"]} for s in self.data.get("chords") or []]
        self.starts = [s["t"] for s in self.segs]
        self.beats: list[float] = list(self.data.get("beats") or [])
        self.down = int(self.data.get("downbeat") or 0)
        self.bpm = float(self.data.get("bpm") or 0)
        sheet = self.data.get("sheet") or {}
        self.sheet = []
        for ln in sheet.get("lines") or []:
            text, chords = ln.get("text", ""), ln.get("chords", [])
            bare = text
            if ln["kind"] in ("chords", "mixed"):  # el renglón sin los acordes (que se dibujan aparte, transportados)
                for c in chords:
                    bare = bare[: c["col"]] + " " * len(c["n"]) + bare[c["col"] + len(c["n"]):]
            if ln["kind"] == "section":
                text = section_name(text)
            self.sheet.append({"kind": ln["kind"], "text": text, "bare": bare.rstrip(), "t": float(ln.get("t", 0)),
                               "chords": [{"col": c["col"], "n": self.label(c["n"])} for c in chords]})
        self.sheet_t = [ln["t"] for ln in self.sheet]
        self.source = self.data.get("source")
        self.sections = [(ln["t"], ln["text"]) for ln in self.sheet if ln["kind"] == "section"]

    def name(self, sym: str, shift: int) -> str:
        if sym == "N":
            return "—"
        return K.transpose(sym, shift, self.flats, self.latin)

    def label(self, sym: str) -> str:
        return self.name(sym, self.shift)

    def shape_of(self, sym: str) -> str:
        """Con cejilla se toca otra forma: un La con cejilla en el 2 es un Sol de forma."""
        return "N" if sym == "N" else K.transpose(sym, self.shift - self.capo, self.flats)

    @property
    def ok(self) -> bool:
        return bool(self.segs)

    def at(self, t: float) -> int:
        return bisect.bisect_right(self.starts, t) - 1

    def beat_at(self, t: float) -> tuple[int, int, float]:
        """(número de pulso dentro del compás 0..3, número de compás, fracción del pulso)."""
        b = self.beats
        i = bisect.bisect_right(b, t) - 1
        if i < 0 or not b:
            return -1, -1, 0.0
        nxt = b[i + 1] if i + 1 < len(b) else b[i] + 60 / max(self.bpm, 40)
        frac = (t - b[i]) / max(1e-3, nxt - b[i])
        k = i - self.down
        return k % 4, k // 4, frac

    def section_at(self, t: float) -> str:
        name = ""
        for st, n in self.sections:
            if st > t:
                break
            name = n
        return name

    def section_span(self, t: float, end: float) -> tuple[float, float] | None:
        """El principio y el fin de la parte en la que se está (para repetirla)."""
        if self.sections:
            starts = [s for s, _ in self.sections]
            i = bisect.bisect_right(starts, t) - 1
            if i >= 0:
                b = starts[i + 1] if i + 1 < len(starts) else end
                if b - starts[i] >= 4:
                    return starts[i], b
        if self.beats:  # sin partes: los 4 compases en los que se está
            bars = self.beats[self.down::4]
            i = max(0, bisect.bisect_right(bars, t) - 1)
            a = bars[i - i % 4] if bars else t
            b = bars[min(len(bars) - 1, i - i % 4 + 4)] if bars else t + 8
            return (a, b) if b > a else None
        return None

    def sheet_at(self, t: float) -> int:
        return max(0, bisect.bisect_right(self.sheet_t, t + 0.4) - 1) if self.sheet else -1

    def window(self, t: float, before: float = 2.0, after: float = 10.0) -> list[dict]:
        i = max(0, self.at(t - before))
        out = []
        while i < len(self.segs) and self.segs[i]["t"] < t + after:
            out.append(self.segs[i])
            i += 1
        return out

    def view(self) -> dict:
        names = sorted({s["n"] for s in self.segs if s["n"] != "N"}, key=lambda n: self.starts[next(
            i for i, s in enumerate(self.segs) if s["n"] == n)])
        return {"ok": self.ok, "key": self.key, "bpm": round(self.bpm), "capo": self.capo,
                "segs": [{"t": s["t"], "e": s["e"], "n": s["show"]} for s in self.segs],
                "shapes": {self.label(n): diagram(self.shape_of(n), self.label(n)) for n in names},
                "sheet": self.sheet, "source": self.source or {}, "sections": [{"t": a, "n": b} for a, b in self.sections],
                "bars": self.beats[self.down::4], "beats": self.beats}


def diagram(shape: str, shown: str) -> dict:
    g = K.guitar(shape)
    keys = K.piano(shape)
    bn = K.bass_note(shape)
    bass = K.bass_fret(bn) if bn is not None else (0, 0)
    return {"name": shown, "guitar": g, "piano": keys, "bass": {"string": bass[0], "fret": bass[1],
                                                                 "note": K.name(bn, "") if bn is not None else ""}}


class Practice:
    """Metrónomo enganchado al pulso del tema y repetir de A a B."""

    def __init__(self) -> None:
        self.a: float | None = None
        self.b: float | None = None
        self.metro = False
        self.passes = 0  # vueltas de la parte que se repite
        self._next = 0.0  # hasta dónde ya se programaron los golpes

    def reset(self, t: float) -> None:
        self._next = t

    @property
    def looping(self) -> bool:
        return self.a is not None and self.b is not None and self.b > self.a + 0.5

    def mark(self, t: float) -> str:
        """Cada toque: A, después B (y repite), y el tercero suelta."""
        self.passes = 0
        if self.a is None or (self.a is not None and self.b is not None):
            if self.looping:
                self.a = self.b = None
                return "off"
            self.a, self.b = t, None
            return "a"
        if t <= self.a + 0.5:
            self.a, t = t, self.a
        self.b = t
        return "b"

    def clicks(self, beats: list[float], down: int, t: float, ahead: float = 0.12) -> list[tuple[float, bool]]:
        """Golpes que caen entre lo ya programado y t + ahead: (momento, ¿es el 1 del compás?)."""
        if not self.metro or not beats:
            return []
        lo, hi = max(self._next, t - 0.02), t + ahead
        if hi <= lo:
            return []
        i = bisect.bisect_left(beats, lo)
        out = []
        while i < len(beats) and beats[i] < hi:
            out.append((beats[i], (i - down) % 4 == 0))
            i += 1
        self._next = hi
        return out
