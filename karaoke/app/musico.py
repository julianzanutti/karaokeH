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
                   "Para repetir la parte que te cuesta: Pausa → Practicar una parte."},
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


def lyric_sections(lines: list[dict], end: float, chorus: set[int]) -> list[tuple[float, str]]:
    """Las partes del tema cuando no hay cifrado: se arman con la letra. Los silencios largos separan estrofas y las
    líneas que se repiten son el estribillo. Tiempos de la letra."""
    if len(lines) < 4:
        return []
    hook = [i in chorus for i in range(len(lines))]
    for i in range(1, len(hook) - 1):  # una línea suelta en el medio no corta la parte
        if hook[i - 1] == hook[i + 1] != hook[i]:
            hook[i] = hook[i - 1]
    out: list[tuple[float, str]] = []
    if lines[0]["start"] > 6:
        out.append((0.0, "Intro"))
    n, first = 0, 0
    for i, ln in enumerate(lines):
        gap = ln["start"] - lines[i - 1]["end"] if i else 99
        if i and gap > 12:
            out.append((lines[i - 1]["end"], "Instrumental"))
        if i == 0 or gap > 12 or hook[i] != hook[i - 1] or (gap > 4 and i - first >= 3):
            first = i
            n += not hook[i]
            out.append((max(0.0, ln["start"] - 0.3), "Estribillo" if hook[i] else f"Estrofa {n}"))
    if end - lines[-1]["end"] > 10:
        out.append((lines[-1]["end"], "Final"))
    return [(round(t, 2), name) for t, name in out]


PRE = 4  # compases de pulso que se agregan antes del primero: la cuenta previa del comienzo


def grid(beats: list[float], meter: int = 4) -> list[float]:
    """Los pulsos del tema con los que irían antes del primero."""
    if len(beats) < 2:
        return []
    gaps = sorted(b - a for a, b in zip(beats[:16], beats[1:17]))
    step, n = gaps[len(gaps) // 2], PRE * meter
    return [beats[0] - step * (n - i) for i in range(n)] + list(beats)


class Chords:
    """Los acordes del tema como se muestran: transportados al tono elegido, con cejilla y en la notación elegida."""

    def __init__(self, data: dict | None, shift: int = 0, capo: int = 0, latin: bool = False,
                 parts: list[tuple[float, str]] | None = None):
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
        self.meter = int(self.data.get("meter") or 4)
        self.bpm = float(self.data.get("bpm") or 0)
        self.cents = float(self.data.get("cents") or 0)  # cuánto se aparta la grabación del La 440
        self.grid = grid(self.beats, self.meter)
        sheet = self.data.get("sheet") or {}
        self.sheet = []
        for ln in sheet.get("lines") or []:
            text, chords = ln.get("text", ""), ln.get("chords", [])
            bare = text
            if ln["kind"] in ("chords", "mixed"):  # el renglón sin los acordes (que se dibujan aparte, transportados)
                for c in chords:
                    w = c.get("w", len(c["n"]))
                    bare = bare[: c["col"]] + " " * w + bare[c["col"] + w:]
            if ln["kind"] == "section":
                text = section_name(text)
            self.sheet.append({"kind": ln["kind"], "text": text, "bare": bare.rstrip(), "t": float(ln.get("t", 0)),
                               "chords": [{"col": c["col"], "n": self.label(c["n"])} for c in chords]})
        t = None
        for ln in reversed(self.sheet):  # un título (o un renglón vacío) empieza cuando empieza lo que tiene abajo
            if ln["kind"] in ("section", "blank"):
                ln["t"] = ln["t"] if t is None else t
            t = ln["t"]
        self.sheet_t = [ln["t"] for ln in self.sheet]
        self.source = self.data.get("source")
        self.sections = [(ln["t"], ln["text"]) for ln in self.sheet if ln["kind"] == "section"] or list(parts or [])
        if self.sections and self.sections[0][0] > 6:  # lo que suena antes de la primera parte
            self.sections.insert(0, (0.0, "Intro"))

    def use_sheet(self, rows: list[dict]) -> None:
        """Un cifrado armado con la letra y los acordes del audio (rows: los renglones de cifrado.from_lyrics)."""
        self.sheet = [{"kind": r["kind"], "text": r["text"], "bare": "", "t": r["t"], "chords": r["chords"]} for r in rows]
        self.sheet_t = [r["t"] for r in self.sheet]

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
        """(número de pulso dentro del compás, desde 0, número de compás, fracción del pulso)."""
        b = self.beats
        i = bisect.bisect_right(b, t) - 1
        if i < 0 or not b:
            return -1, -1, 0.0
        nxt = b[i + 1] if i + 1 < len(b) else b[i] + 60 / max(self.bpm, 40)
        frac = (t - b[i]) / max(1e-3, nxt - b[i])
        k = i - self.down
        return k % self.meter, k // self.meter, frac

    def section_at(self, t: float) -> str:
        name = ""
        for st, n in self.sections:
            if st > t:
                break
            name = n
        return name

    def bars(self) -> list[float]:
        return self.beats[self.down::self.meter]

    def snap(self, t: float) -> float:
        """El pulso más cercano: el dedo siempre llega un poco antes o después."""
        i = bisect.bisect_left(self.beats, t)
        near = min(self.beats[max(0, i - 1): i + 1], key=lambda b: abs(b - t), default=t)
        return near if abs(near - t) < 0.7 * 60 / max(self.bpm, 40) else t

    def to_bar(self, t: float) -> float:
        """El comienzo de compás más cercano (una parte empieza en el 1, aunque la letra arranque un poco antes)."""
        near = min(self.bars(), key=lambda b: abs(b - t), default=t)
        return near if abs(near - t) < 0.6 * self.meter * 60 / max(self.bpm, 40) else self.snap(t)

    def part_starts(self, offset: float = 0.0) -> list[float]:
        """Dónde empieza cada parte, en tiempo del audio. Las partes están en tiempo de la letra: si se corrió la letra,
        se corren con ella."""
        return [self.to_bar(s + offset) for s, _ in self.sections]

    def roll(self, t: float, bars: int = 1) -> float:
        """Cuántos segundos antes de `t` empieza una cuenta de tantos compases, siguiendo el pulso del tema."""
        n, g = bars * self.meter, self.grid
        if not g:
            return 0.0
        i = bisect.bisect_left(g, t - 0.03)
        if i < len(g) and abs(g[i] - t) <= 0.03 and i >= n:
            return t - g[i - n]
        k = min(max(i, n), len(g) - 1)  # fuera del pulso: la misma cantidad de golpes, al tempo de ahí
        return g[k] - g[k - n]

    def beats_left(self, pos: float, to: float) -> int:
        """Los golpes que faltan para entrar (el número que se ve en la cuenta)."""
        return max(1, bisect.bisect_left(self.grid, to - 0.03) - bisect.bisect_right(self.grid, pos) + 1)

    def section_span(self, t: float, end: float, offset: float = 0.0) -> tuple[float, float] | None:
        """El principio y el fin de la parte en la que se está (para repetirla), en tiempo del audio y a compás."""
        if self.sections:
            starts = self.part_starts(offset)
            i = bisect.bisect_right(starts, t + 0.05) - 1
            if i >= 0:
                b = starts[i + 1] if i + 1 < len(starts) else end
                if b - starts[i] >= 4:
                    return starts[i], b
        if self.beats:  # sin partes: los 4 compases en los que se está
            bars = self.bars()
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
                "bars": self.bars(), "beats": self.beats, "meter": self.meter, "cents": self.cents,
                "scale": K.scale(self.data.get("key") or "", self.shift, self.flats, self.latin)}


def diagram(shape: str, shown: str) -> dict:
    g = K.guitar(shape)
    keys = K.piano(shape)
    bn = K.bass_note(shape)
    bass = K.bass_fret(bn) if bn is not None else (0, 0)
    return {"name": shown, "guitar": g, "piano": keys, "bass": {"string": bass[0], "fret": bass[1],
                                                                 "note": K.name(bn, "") if bn is not None else ""}}


BASS = (28, 33, 38, 43)  # Mi, La, Re, Sol


def bass_tab(notes: list[list[float]], shift: int = 0) -> list[list[float]]:
    """La línea de bajo como se toca: [desde, hasta, cuerda (0 = Mi, la más grave), traste], sin saltos de mano."""
    out, hand = [], 3.0
    for t0, t1, midi in notes:
        m = int(midi) + shift
        while m < BASS[0]:
            m += 12
        while m > BASS[3] + 14:
            m -= 12
        s, f = min(((s, m - o) for s, o in enumerate(BASS) if 0 <= m - o <= 14),
                   key=lambda x: (0.8 if x[1] == 0 else abs(x[1] - hand)) + 0.15 * x[1])
        if f:
            hand += (f - hand) * 0.5
        out.append([t0, t1, s, f])
    return out


class Practice:
    """Repetir de A a B, subir la velocidad de a poco, tocar solo una vuelta sí y una no. Los saltos, las cuentas y el
    metrónomo los hace el motor, clavados a la muestra: acá se decide qué toca en cada vuelta."""

    def __init__(self) -> None:
        self.a: float | None = None
        self.b: float | None = None
        self.metro = False
        self.ask = False  # una vuelta suena, la otra la tocás solo
        self.train: dict | None = None  # subir la velocidad de a poco: {"to", "step", "every", "laps"}
        self.passes = 0  # vueltas de la parte que se repite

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
        if abs(t - self.a) <= 0.5:
            return "short"  # doble toque: sigue esperando el final
        if t < self.a:
            self.a, t = t, self.a
        self.b = t
        return "b"

    def set_loop(self, a: float | None, b: float | None) -> None:
        self.a, self.b, self.passes = a, b, 0
        if a is None:
            self.ask, self.train = False, None

    @property
    def hush(self) -> bool:
        """Pregunta y respuesta: en las vueltas impares el tema se calla y queda el metrónomo."""
        return self.ask and self.looping and self.passes % 2 == 1

    def faster(self, tempo: float) -> float | None:
        """La velocidad que sigue, o None si ya está en la meta."""
        if not self.train or tempo >= self.train["to"] - 0.001:
            return None
        return round(min(self.train["to"], tempo + self.train["step"]), 2)

    def upcoming(self, tempo: float) -> float | None:
        """La velocidad que tiene que tomar la vuelta que viene, si toca subir."""
        t = self.train
        return self.faster(tempo) if t and t["laps"] + 1 >= t["every"] else None
