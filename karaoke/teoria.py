"""Teoría para músicos: leer un acorde, transportarlo, nombrarlo en cifrado americano o latino y dibujarlo en guitarra,
piano y bajo. No depende de nada: la usan el cerebro (al analizar) y la pantalla (al mostrar)."""
from __future__ import annotations

import re
from functools import lru_cache

SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
LATIN = {"C": "Do", "D": "Re", "E": "Mi", "F": "Fa", "G": "Sol", "A": "La", "B": "Si"}
_NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_LAT_IN = {"DO": "C", "RE": "D", "MI": "E", "FA": "F", "SOL": "G", "LA": "A", "SI": "B"}

# calidad -> intervalos (semitonos desde la fundamental). La clave es como se escribe después de la nota.
QUALITY: dict[str, tuple[int, ...]] = {
    "": (0, 4, 7), "m": (0, 3, 7), "7": (0, 4, 7, 10), "m7": (0, 3, 7, 10), "maj7": (0, 4, 7, 11),
    "sus4": (0, 5, 7), "sus2": (0, 2, 7), "dim": (0, 3, 6), "dim7": (0, 3, 6, 9), "m7b5": (0, 3, 6, 10),
    "aug": (0, 4, 8), "6": (0, 4, 7, 9), "m6": (0, 3, 7, 9), "9": (0, 4, 7, 10, 2), "m9": (0, 3, 7, 10, 2),
    "add9": (0, 4, 7, 2), "madd9": (0, 3, 7, 2), "7sus4": (0, 5, 7, 10), "5": (0, 7), "mmaj7": (0, 3, 7, 11),
    "11": (0, 4, 7, 10, 5), "13": (0, 4, 7, 10, 9),
}
_ALIAS = [  # cómo lo escriben en las páginas -> calidad
    (r"^(maj7|ma7|M7|7M|Δ7?|j7)", "maj7"), (r"^(m7b5|m7\(b5\)|ø7?|-7b5)", "m7b5"), (r"^(dim7|°7|o7)", "dim7"),
    (r"^(dim|°|o)(?![a-z])", "dim"), (r"^(aug|\+5|\+)", "aug"), (r"^(m\(?maj7\)?|mM7|m\(7M\)|m7M)", "mmaj7"),
    (r"^(m7|min7|-7)", "m7"), (r"^(m9|min9)", "m9"), (r"^(m6|min6)", "m6"), (r"^(madd9|m\(add9\)|m\(9\))", "madd9"),
    (r"^(m|min|-)(?!aj)", "m"), (r"^(7sus4|7sus)", "7sus4"), (r"^(sus4|sus|4)(?!\d)", "sus4"), (r"^(sus2|2)(?!\d)", "sus2"),
    (r"^(add9|\(9\)|add2)", "add9"), (r"^13", "13"), (r"^11", "11"), (r"^9", "9"), (r"^7", "7"), (r"^6", "6"),
    (r"^5", "5"),
]
CHORD_RE = re.compile(r"^(?P<root>[A-G](?:#|b)?|(?:Do|Re|Mi|Fa|Sol|La|Si)(?:#|b)?)(?P<rest>[^/\s]*)(?:/(?P<bass>[A-G](?:#|b)?|(?:Do|Re|Mi|Fa|Sol|La|Si)(?:#|b)?))?$")


def note_index(name: str) -> int | None:
    if not name:
        return None
    base = name.rstrip("#b")
    acc = name[len(base):]
    letter = _LAT_IN.get(base.upper()) or (base.upper() if base.upper() in _NOTE else None)
    if letter is None:
        return None
    return (_NOTE[letter] + acc.count("#") - acc.count("b")) % 12


@lru_cache(maxsize=4096)
def parse(sym: str) -> tuple[int, str, int | None] | None:
    """'F#m7/C#' -> (6, 'm7', 1). None si no parece un acorde."""
    sym = (sym or "").strip().replace("♯", "#").replace("♭", "b")
    m = CHORD_RE.match(sym)
    if not m:
        return None
    root = note_index(m.group("root"))
    if root is None:
        return None
    rest = m.group("rest") or ""
    q = None
    if rest == "":
        q = ""
    else:
        for pat, name in _ALIAS:
            mm = re.match(pat, rest)
            if mm:
                q = name
                tail = rest[mm.end():]
                if tail and not re.fullmatch(r"[\(\)\d#b+\-add/sus]*", tail):
                    return None
                break
        if q is None:
            return None
    bass = note_index(m.group("bass")) if m.group("bass") else None
    return root, q, bass


def is_chord(sym: str) -> bool:
    return parse(sym) is not None


def name(root: int, q: str, bass: int | None = None, flats: bool = False, latin: bool = False) -> str:
    def n(i: int) -> str:
        s = (FLAT if flats else SHARP)[i % 12]
        return LATIN[s[0]] + s[1:] if latin else s
    return n(root) + q + (f"/{n(bass)}" if bass is not None and bass != root else "")


def uses_flats(key_root: int, minor: bool) -> bool:
    """Las tonalidades con bemoles se escriben con bemoles (Fa, Sib, Mib... y sus relativas)."""
    major = (key_root + 3) % 12 if minor else key_root
    return major in (5, 10, 3, 8, 1)


def transpose(sym: str, k: int, flats: bool | None = None, latin: bool = False) -> str:
    p = parse(sym)
    if not p:
        return sym
    r, q, b = p
    if flats is None:
        flats = "b" in sym.split("/")[0][1:3]
    return name(r + k, q, None if b is None else b + k, flats, latin)


def notes(sym: str) -> list[int]:
    p = parse(sym)
    if not p:
        return []
    r, q, b = p
    out = [(r + i) % 12 for i in QUALITY[q]]
    return ([b] if b is not None and b not in out[:1] else []) + out


def simple(q: str) -> str:
    """La calidad básica para detectar del audio: mayor, menor y unas pocas más."""
    if q in ("", "6", "add9", "9", "11", "13", "5"):
        return ""
    if q in ("m", "m6", "m9", "madd9", "mmaj7"):
        return "m"
    if q in ("m7", "m7b5"):
        return "m7" if q == "m7" else "dim"
    if q in ("dim", "dim7"):
        return "dim"
    if q == "7sus4":
        return "sus4"
    return q


# ---------------------------------------------------------------- guitarra
# formas abiertas conocidas: cuerdas de la 6ª (Mi grave) a la 1ª; -1 = no se toca
OPEN: dict[str, list[int]] = {
    "C": [-1, 3, 2, 0, 1, 0], "D": [-1, -1, 0, 2, 3, 2], "E": [0, 2, 2, 1, 0, 0], "G": [3, 2, 0, 0, 0, 3],
    "A": [-1, 0, 2, 2, 2, 0], "Am": [-1, 0, 2, 2, 1, 0], "Dm": [-1, -1, 0, 2, 3, 1], "Em": [0, 2, 2, 0, 0, 0],
    "C7": [-1, 3, 2, 3, 1, 0], "D7": [-1, -1, 0, 2, 1, 2], "E7": [0, 2, 0, 1, 0, 0], "G7": [3, 2, 0, 0, 0, 1],
    "A7": [-1, 0, 2, 0, 2, 0], "B7": [-1, 2, 1, 2, 0, 2], "Am7": [-1, 0, 2, 0, 1, 0], "Dm7": [-1, -1, 0, 2, 1, 1],
    "Em7": [0, 2, 0, 0, 0, 0], "Cmaj7": [-1, 3, 2, 0, 0, 0], "Dmaj7": [-1, -1, 0, 2, 2, 2], "Fmaj7": [-1, -1, 3, 2, 1, 0],
    "Gmaj7": [3, 2, 0, 0, 0, 2], "Amaj7": [-1, 0, 2, 1, 2, 0], "Emaj7": [0, 2, 1, 1, 0, 0], "Dsus4": [-1, -1, 0, 2, 3, 3],
    "Asus4": [-1, 0, 2, 2, 3, 0], "Esus4": [0, 2, 2, 2, 0, 0], "Dsus2": [-1, -1, 0, 2, 3, 0], "Asus2": [-1, 0, 2, 2, 0, 0],
    "Cadd9": [-1, 3, 2, 0, 3, 0], "Gadd9": [3, 0, 0, 2, 0, 3], "E5": [0, 2, 2, -1, -1, -1], "A5": [-1, 0, 2, 2, -1, -1],
    "D5": [-1, -1, 0, 2, 3, -1], "Am6": [-1, 0, 2, 2, 1, 2], "A6": [-1, 0, 2, 2, 2, 2], "D6": [-1, -1, 0, 2, 0, 2],
    "Ddim": [-1, -1, 0, 1, 3, 1], "Bm7b5": [-1, 2, 3, 2, 3, -1], "Bdim": [-1, 2, 3, 4, 3, -1],
}
# formas móviles con cejilla, relativas a la fundamental en la 6ª (E) o en la 5ª (A) cuerda
LOW = -99  # un traste antes que la fundamental (-1 ya quiere decir "no se toca")
SHAPE_E: dict[str, list[int]] = {
    "": [0, 2, 2, 1, 0, 0], "m": [0, 2, 2, 0, 0, 0], "7": [0, 2, 0, 1, 0, 0], "m7": [0, 2, 0, 0, 0, 0],
    "maj7": [0, -1, 1, 1, 0, -1], "sus4": [0, 2, 2, 2, 0, 0], "5": [0, 2, 2, -1, -1, -1], "6": [0, -1, -1, 1, 2, 0],
    "m6": [0, -1, -1, 0, 2, 0], "9": [0, -1, 0, 1, 0, 2], "7sus4": [0, 2, 0, 2, 0, 0], "aug": [0, -1, 2, 1, 1, 0],
    "dim": [0, 1, 2, 0, -1, -1], "dim7": [0, -1, LOW, 0, LOW, -1], "m7b5": [0, -1, 0, 0, LOW, -1], "add9": [0, 2, 4, 1, 0, 0],
    "mmaj7": [0, 2, 1, 0, 0, 0], "sus2": [0, 2, 4, 4, 0, 0], "madd9": [0, 2, 4, 0, 0, 0], "m9": [0, 2, 0, 0, 0, 2],
    "11": [0, 0, 0, 1, 0, 0], "13": [0, -1, 0, 1, 2, -1],
}
SHAPE_A: dict[str, list[int]] = {
    "": [-1, 0, 2, 2, 2, 0], "m": [-1, 0, 2, 2, 1, 0], "7": [-1, 0, 2, 0, 2, 0], "m7": [-1, 0, 2, 0, 1, 0],
    "maj7": [-1, 0, 2, 1, 2, 0], "sus4": [-1, 0, 2, 2, 3, 0], "sus2": [-1, 0, 2, 2, 0, 0], "5": [-1, 0, 2, 2, -1, -1],
    "6": [-1, 0, 2, 2, 2, 2], "m6": [-1, 0, 2, 2, 1, 2], "9": [-1, 0, LOW, 0, 0, 0], "add9": [-1, 0, 2, 4, 2, 0],
    "7sus4": [-1, 0, 2, 0, 3, 0], "dim": [-1, 0, 1, 2, 1, -1], "dim7": [-1, 0, 1, 2, 1, 2], "m7b5": [-1, 0, 1, 0, 1, -1],
    "aug": [-1, 0, 3, 2, 2, 1], "mmaj7": [-1, 0, 2, 1, 1, 0], "m9": [-1, 0, -2, 0, 0, -1], "madd9": [-1, 0, 2, 4, 1, 0],
    "11": [-1, 0, 0, 0, 2, 0], "13": [-1, 0, -1, 0, 2, 2],
}


@lru_cache(maxsize=1024)
def guitar(sym: str) -> dict:
    """Cómo se toca en la guitarra: {"frets": [6 cuerdas], "base": traste de arriba, "barre": traste de la cejilla}."""
    p = parse(sym)
    if not p:
        return {}
    r, q, b = p
    key = SHARP[r] + q
    flat_key = FLAT[r] + q
    shape = OPEN.get(key) or OPEN.get(flat_key)
    if shape:
        frets = list(shape)
        barre = 0
    else:
        opts = []
        if q in SHAPE_E:
            opts.append(((r - 4) % 12 or 12, SHAPE_E[q]))
        if q in SHAPE_A:
            opts.append(((r - 9) % 12 or 12, SHAPE_A[q]))
        if not opts:
            return guitar(SHARP[r] + simple(q)) if simple(q) != q else {}
        fret, rel = min(opts, key=lambda x: x[0])
        rel = [-1 if x == LOW else None if x == -1 else x for x in rel]
        if fret + min(x for x in rel if x is not None) < 0:
            fret += 12  # no entra tan abajo: se toca una octava arriba
        frets = [-1 if x is None else fret + x for x in rel]
        barre = fret if min(x for x in frets if x >= 0) == fret else 0
    if b is not None and b != r:  # acorde con bajo: la nota grave va en la 6ª o la 5ª cuerda si queda cerca
        played = [x for x in frets if x > 0]
        lo, hi = (min(played), max(played)) if played else (0, 3)
        for s, open_note in ((0, 4), (1, 9)):
            f = (b - open_note) % 12
            if f == 0 or lo - 1 <= f <= hi + 1 or (lo <= 3 and f <= 4):
                frets[s] = f
                if s == 1:
                    frets[0] = -1
                break
    played = [x for x in frets if x > 0]
    top = max(played) if played else 0
    base = 1 if top <= 4 else min(played)
    return {"frets": frets, "base": base, "barre": barre}


def easy_capo(names: list[str], shift: int = 0) -> int:
    """La cejilla que deja más acordes con forma abierta (0 = sin cejilla es igual de cómodo). names: los acordes del
    tema en orden, repetidos las veces que suenan; shift: el tono elegido."""
    from collections import Counter

    count = Counter(names)
    total = sum(count.values())
    if not total:
        return 0

    def hard(capo: int) -> float:
        bad = sum(n for s, n in count.items() if guitar(transpose(s, shift - capo)).get("barre")
                  or name(*(parse(transpose(s, shift - capo)) or (0, "?"))[:2]) not in OPEN)
        return bad / total + 0.02 * capo  # a igual comodidad, la cejilla más abajo

    best = min(range(8), key=hard)
    return best if hard(best) < hard(0) - 0.25 else 0  # si no cambia bastante, no vale la pena


def piano(sym: str) -> list[int]:
    """Teclas (0 = Do central) de una posición cómoda: el bajo abajo y el acorde arriba."""
    p = parse(sym)
    if not p:
        return []
    r, q, b = p
    root = r if r >= 0 else 0
    chord = sorted({root + i for i in QUALITY[q]})
    if b is not None and b != r:
        chord = [b - 12 if b <= root else b - 12] + chord
    return chord


def bass_note(sym: str) -> int | None:
    p = parse(sym)
    if not p:
        return None
    return p[2] if p[2] is not None else p[0]


def bass_fret(note: int) -> tuple[int, int]:
    """La nota más grave cómoda en un bajo de 4 cuerdas (Mi La Re Sol): (cuerda 0..3 desde Mi, traste)."""
    for s, open_note in enumerate((4, 9, 2, 7)):
        f = (note - open_note) % 12
        if f <= 4:
            return s, f
    return 0, (note - 4) % 12


def display(sym: str, shift: int = 0, latin: bool = False, flats: bool | None = None) -> str:
    return transpose(sym, shift, flats, latin) if (shift or latin or flats is not None) else sym


def key_name(root: int, minor: bool, latin: bool = False) -> str:
    flats = uses_flats(root, minor)
    return name(root, "m" if minor else "", None, flats, latin)


SCALES = {"M": ((0, 2, 4, 7, 9), (0, 2, 4, 5, 7, 9, 11)), "m": ((0, 3, 5, 7, 10), (0, 2, 3, 5, 7, 8, 10))}


def scale(key: str, shift: int = 0, flats: bool = False, latin: bool = False) -> dict:
    """Las notas para improvisar sobre el tema: la pentatónica de su tono (no falla nunca) y la escala entera."""
    k = parse(key)
    if not k:
        return {}
    root, minor = (k[0] + shift) % 12, k[1] == "m"
    penta, full = SCALES["m" if minor else "M"]
    return {"root": root, "name": ("Pentatónica menor de " if minor else "Pentatónica mayor de ") + name(root, "", None, flats, latin),
            "penta": [(root + i) % 12 for i in penta], "full": [(root + i) % 12 for i in full],
            "names": [name(i, "", None, flats, latin) for i in range(12)]}
