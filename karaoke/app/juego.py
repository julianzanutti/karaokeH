"""Reglas del juego: modos (solo, dueto, batalla, pasar el micro), quién canta cada línea, notas doradas, puntaje en vivo
de cada jugador, valoración de cada línea, combos y estrellas. No toca la pantalla ni el sonido.
"""
from __future__ import annotations

import math
import statistics
from collections import Counter
from typing import Any

from ..lyrics import norm

MODES = {
    "solo": {"label": "Solo", "min": 1, "max": 1, "desc": "Vos, el micrófono y la canción."},
    "duo": {"label": "Dueto", "min": 2, "max": 2, "desc": "Cada uno canta su parte y suman juntos."},
    "versus": {"label": "Batalla", "min": 2, "max": 4, "desc": "Todos a la vez. Gana el que mejor afina."},
    "relay": {"label": "Pasar el micro", "min": 2, "max": 4, "desc": "Por turnos, con un solo micrófono."},
}
SLOT_COLORS = ["#ff3d7f", "#3dd6ff", "#ffd23d", "#5dff9b"]
JOINT = "#ffd23d"  # color de las líneas que cantan todos juntos
DIFFICULTY = {  # full / half: semitonos de margen; need: qué parte del tema hay que clavar para el puntaje máximo
    "facil": {"full": 1.5, "half": 2.5, "need": 0.65, "label": "Fácil"},
    "normal": {"full": 1.0, "half": 2.0, "need": 0.8, "label": "Normal"},
    "dificil": {"full": 0.6, "half": 1.2, "need": 0.88, "label": "Difícil"},
    "experto": {"full": 0.4, "half": 0.8, "need": 0.93, "label": "Experto"},
}
RATINGS = [  # (mínimo, clave, cartel, puntos)
    (0.93, "perfect", "¡PERFECTO!", 1.0),
    (0.78, "great", "¡GENIAL!", 0.75),
    (0.55, "good", "BIEN", 0.45),
    (0.30, "ok", "FLOJO", 0.15),
    (-1.0, "bad", "UY…", 0.0),
]
EDGE = 0.35  # margen antes y después de cada línea (s)

MIX_PRESETS = {
    "karaoke": "Karaoke", "sin_voz": "Solo instrumentos", "solo_voz": "Solo voz", "original": "Original",
    "con_coros": "Karaoke con coros", "sin_bateria": "Sin batería", "sin_bajo": "Sin bajo",
    "sin_resto": "Sin guitarras ni teclados", "solo_bateria": "Solo batería", "bateria_bajo": "Batería y bajo",
}


def preset_mix(name: str, guide: float = 0.15) -> dict[str, float]:
    m = {"guide": 1.0, "backing": 1.0, "drums": 1.0, "bass": 1.0, "other": 1.0}
    if name in ("karaoke", "sin_bateria"):
        m.update(guide=guide, backing=guide)
    if name == "sin_voz":
        m.update(guide=0.0, backing=0.0)
    elif name == "solo_voz":
        m.update(drums=0.0, bass=0.0, other=0.0)
    elif name == "sin_bateria":
        m.update(drums=0.0)
    elif name == "con_coros":
        m.update(guide=guide)
    elif name == "sin_bajo":
        m.update(bass=0.0)
    elif name == "sin_resto":
        m.update(other=0.0)
    elif name == "solo_bateria":
        m.update(guide=0.0, backing=0.0, bass=0.0, other=0.0)
    elif name == "bateria_bajo":
        m.update(guide=0.0, backing=0.0, other=0.0)
    return m


def pitch_dist(a: float, b: float) -> float:
    """Distancia en semitonos ignorando la octava (todos cantan en su registro)."""
    d = (a - b) % 12
    return min(d, 12 - d)


# ---------------------------------------------------------------- reparto de la letra
def stanzas(lines: list[dict]) -> list[list[int]]:
    """Estrofas: grupos de líneas separados por silencios largos (o mucho mayores que lo normal)."""
    if not lines:
        return []
    gaps = [max(0.0, b["start"] - a["end"]) for a, b in zip(lines, lines[1:])]
    med = sorted(gaps)[len(gaps) // 2] if gaps else 0
    cut = max(2.2, med * 3)
    out = [[0]]
    for i in range(1, len(lines)):
        if gaps[i - 1] >= cut or len(out[-1]) >= 8:
            out.append([i])
        else:
            out[-1].append(i)
    k = len(out) - 1
    while k > 0:  # una línea suelta se pega a la estrofa anterior
        if len(out[k]) == 1 and len(out[k - 1]) < 10:
            out[k - 1] += out.pop(k)
        k -= 1
    return out


def chorus_set(lines: list[dict]) -> set[int]:
    """Líneas del estribillo: las que se repiten en el tema."""
    keys = [norm(ln["text"]) for ln in lines]
    count = Counter(k for k in keys if len(k) > 3)
    return {i for i, k in enumerate(keys) if count.get(k, 0) >= 2}


def _median_pitch(line: dict, pitch: dict | None) -> float | None:
    if not pitch:
        return None
    hop = pitch["hop"]
    v = sorted(x / 10 for x in pitch["midi"][int(line["start"] / hop): math.ceil(line["end"] / hop)] if x)
    return v[len(v) // 2] if len(v) >= 5 else None


def auto_parts(lines: list[dict], method: str = "stanza", pitch: dict | None = None) -> list[str]:
    """Reparte un tema en dos voces (a, b) o juntos (ab).

    "stanza": una estrofa cada uno y el estribillo juntos · "register": por la altura de la voz original (duetos
    hombre/mujer) · "line": línea por línea."""
    alt = ["b" if i % 2 else "a" for i in range(len(lines))]
    if method == "line":
        return alt
    if method == "register":
        med = [_median_pitch(ln, pitch) for ln in lines]
        known = sorted(x for x in med if x is not None)
        if len(known) >= 4:
            lo, hi = known[int(len(known) * 0.3)], known[int(len(known) * 0.7)]
            if hi - lo >= 2.5:
                cut, prev, out = (lo + hi) / 2, "a", []
                for x in med:
                    prev = prev if x is None else ("b" if x >= cut else "a")
                    out.append(prev)
                return out
        # la voz no cambia de registro: no hay dos cantantes distintos, se reparte por estrofas
    ch = chorus_set(lines)
    sts = stanzas(lines)
    joint = [sum(i in ch for i in st) >= math.ceil(len(st) / 2) for st in sts]
    if sum(len(st) for st, j in zip(sts, joint) if j) > len(lines) * 0.4:
        # tema muy repetido: si todo el estribillo fuera "juntos" casi no habría dueto; juntos va solo el último
        last = len(joint) - 1 - joint[::-1].index(True)
        joint = [k == last and len(sts) > 2 for k in range(len(sts))]
    parts, turn = ["a"] * len(lines), 0
    for st, j in zip(sts, joint):
        for i in st:
            parts[i] = "ab" if j else "b" if turn % 2 else "a"
        turn += not j
    return parts if "a" in parts and "b" in parts else alt


def owners(lines: list[dict], mode: str, n: int, parts: list[str] | None = None, relay: str = "stanza",
           pitch: dict | None = None, split: str = "stanza") -> list[list[int]]:
    """Quién canta cada línea: índices de jugador."""
    if mode in ("solo", "versus") or n < 2:
        return [list(range(n)) for _ in lines]
    if mode == "duo":
        p = parts if parts and "b" in parts else auto_parts(lines, split, pitch)
        return [[0, 1] if x == "ab" else [1] if x == "b" else [0] for x in p]
    if relay == "line":
        groups = [[i] for i in range(len(lines))]
    elif relay == "pair":
        groups = [list(range(i, min(i + 2, len(lines)))) for i in range(0, len(lines), 2)]
    else:
        groups = stanzas(lines)
    out: list[list[int]] = [[0]] * len(lines)
    for k, g in enumerate(groups):
        for i in g:
            out[i] = [k % n]
    return out


# ---------------------------------------------------------------- notas
def note_segments(pitch: dict | None) -> list[dict[str, Any]]:
    """La línea de afinación convertida en barras: [{t0, t1, m}]."""
    if not pitch:
        return []
    hop, out, cur = pitch["hop"], [], None
    for i, m10 in enumerate(pitch["midi"]):
        if not m10:
            cur = None
            continue
        m = m10 / 10
        if cur and abs(m - cur["m"]) < 0.8:
            cur["n"] += 1
            cur["sum"] += m
            cur["m"] = cur["sum"] / cur["n"]
            cur["t1"] = (i + 1) * hop
        else:
            cur = {"t0": i * hop, "t1": (i + 1) * hop, "m": m, "sum": m, "n": 1}
            out.append(cur)
    return [{"t0": s["t0"], "t1": s["t1"], "m": round(s["m"])} for s in out if s["t1"] - s["t0"] >= 0.08]


def golden(segs: list[dict], frac: float = 0.05) -> list[dict]:
    """Notas doradas: las más largas del tema (valen extra y brillan)."""
    long = sorted((i for i, s in enumerate(segs) if s["t1"] - s["t0"] >= 0.55),
                  key=lambda i: segs[i]["t0"] - segs[i]["t1"])
    pick = set(long[: max(3, round(len(segs) * frac))])
    return [{**s, "gold": i in pick} for i, s in enumerate(segs)]


def scale_of(pitch: dict | None, key: int = 0) -> list[bool] | None:
    """Las 7 notas que más suenan en el tema (en el tono elegido): hacia ahí corrige el afinador."""
    h = [0] * 12
    for v in (pitch or {}).get("midi", ()):
        if v:
            h[round(v / 10) % 12] += 1
    if sum(h) < 50:
        return None
    top = sorted(range(12), key=lambda i: -h[i])[:7]
    out = [False] * 12
    for i in top:
        out[(i + key) % 12] = True
    return out


def stars(score: float) -> float:
    return max(0.0, min(5.0, round(score / 1000) / 2))


def verdict(score: float) -> str:
    for lo, txt in ((9500, "¡LEYENDA!"), (8500, "¡Estrella de rock!"), (7000, "¡Tremendo!"), (5500, "¡Muy bien!"),
                    (4000, "Nada mal"), (2000, "Se le puso onda")):
        if score >= lo:
            return txt
    return "Lo importante es participar"


def song_difficulty(pitch: dict | None, lines: list[dict]) -> int:
    """Dificultad del tema (1 a 5, 0 = no se sabe) por rango de notas, saltos y velocidad de la letra."""
    segs = note_segments(pitch)
    if len(segs) < 10 or not lines:
        return 0
    ms = sorted(s["m"] for s in segs)
    rng = ms[int(len(ms) * 0.95)] - ms[int(len(ms) * 0.05)]
    jumps = sum(min(7, abs(b["m"] - a["m"])) for a, b in zip(segs, segs[1:])) / len(segs)
    wps = sum(len(ln.get("words") or ()) for ln in lines) / (sum(max(0, ln["end"] - ln["start"]) for ln in lines) or 1)
    raw = (rng - 16) / 6 + (jumps - 2.4) / 0.4 + (wps - 1.1) / 0.6  # calibrado con rock nacional
    return max(1, min(5, round(3 + raw * 0.6)))


# ---------------------------------------------------------------- una actuación
class _Player:
    def __init__(self, difficulty: str):
        self.diff = DIFFICULTY.get(difficulty, DIFFICULTY["normal"])
        self.total = self.hit = self.gold_hit = self.line_tot = self.line_hit = self.line_pts = 0.0
        self.all = self.gold_all = 0.0
        self.lines_all = self.rated = self.combo = self.best_combo = 0
        self.counts: Counter[str] = Counter()
        self.seg_hit: dict[float, float] = {}  # nota dorada (por su comienzo) -> segundos clavados
        self.sung: Counter[int] = Counter()  # las notas que de verdad cantó afinadas (para conocer su registro)


class Performance:
    """players: [{"difficulty", "nomic"}]; own: lo que devuelve owners()."""

    def __init__(self, lines: list[dict], pitch: dict, players: list[dict], own: list[list[int]], key: float = 0,
                 gold: bool = True, offset: float = 0.0):
        self.n, self.key, self.gold = len(players), key, gold
        self.offset = offset  # la letra corrida a mano: corre las líneas, no las notas (que ya están en su lugar)
        self.p = [_Player(p.get("difficulty", "normal")) for p in players]
        self.update(lines, pitch, own)

    def update(self, lines: list[dict], pitch: dict, own: list[list[int]]) -> None:
        """Llegó la letra o las notas definitivas (el tema se empezó a cantar a medio separar): se rehace el mapa sin
        perder lo que ya se cantó."""
        self.lines, self.pitch, self.own = lines, pitch, own
        self.hop = hop = pitch["hop"]
        midi = pitch["midi"]
        n = len(midi)
        self.everyone = all(len(o) == self.n for o in own)
        segs = note_segments(pitch)
        self.segs = golden(segs) if self.gold else [{**s, "gold": False} for s in segs]
        self.seg_of = [-1] * n
        for k, s in enumerate(self.segs):
            for i in range(round(s["t0"] / hop), min(n, round(s["t1"] / hop))):
                self.seg_of[i] = k
        self.line_of = [-1] * n
        off = self.offset
        for li, ln in enumerate(lines):
            for i in range(max(0, int((ln["start"] + off - EDGE) / hop)), min(n, math.ceil((ln["end"] + off + EDGE) / hop))):
                if self.line_of[i] < 0 or i * hop >= ln["start"] + off:
                    self.line_of[i] = li
        # lo máximo que puede juntar cada jugador (el puntaje va subiendo hasta su final)
        voiced = [0.0] * len(lines)
        for p in self.p:
            p.all = p.gold_all = 0.0
            p.lines_all = 0
        everyone = list(range(self.n))
        for i, m in enumerate(midi):
            if not m:
                continue
            li = self.line_of[i]
            if li >= 0:
                voiced[li] += hop
            is_gold = self.seg_of[i] >= 0 and self.segs[self.seg_of[i]]["gold"]
            for k in own[li] if li >= 0 else everyone if self.everyone else ():
                self.p[k].all += hop
                if is_gold:
                    self.p[k].gold_all += hop
        self.voiced = voiced
        for li, v in enumerate(voiced):
            if v >= 0.5:
                for k in own[li]:
                    self.p[k].lines_all += 1
        # A medio separar solo se conocen las notas del principio: se calcula cuánto habrá en total, para que el puntaje
        # crezca parejo en vez de arrancar en 10.000.
        more = float(pitch.get("total") or 0) / max(1.0, n * hop)
        if pitch.get("partial") and more > 1:
            for p in self.p:
                p.all *= more
                p.gold_all *= more
                p.lines_all = round(p.lines_all * more)
        for s in self.segs:
            s["line"] = self.line_at((s["t0"] + s["t1"]) / 2)

    def line_at(self, t: float) -> int:
        i = round(t / self.hop)
        return self.line_of[i] if 0 <= i < len(self.line_of) else -1

    def ref_at(self, t: float) -> float | None:
        i = round(t / self.hop)
        v = self.pitch["midi"][i] if 0 <= i < len(self.pitch["midi"]) else 0
        return v / 10 + self.key if v else None

    def active_at(self, t: float) -> list[int]:
        li = self.line_at(t)
        return self.own[li] if li >= 0 else list(range(self.n)) if self.everyone else []

    def step(self, reads: list[tuple[float | None, float] | None], dt: float) -> list[dict | None]:
        """reads[k] = (nota, momento del tema) de cada jugador, o None si canta sin micrófono.
        Devuelve por jugador {"q": 1 | 0.5 | 0 | None, "gold": bool}."""
        out: list[dict | None] = []
        for P, k, r in zip(self.p, range(self.n), reads):
            if r is None:
                out.append(None)
                continue
            note, t = r
            fi = round(t / self.hop)
            li = self.line_of[fi] if 0 <= fi < len(self.line_of) else -1
            ref = self.ref_at(t)
            if ref is None or not (k in self.own[li] if li >= 0 else self.everyone):
                out.append({"q": None, "gold": False})
                continue
            si = self.seg_of[fi]
            seg = self.segs[si] if si >= 0 else None
            gold = bool(seg and seg["gold"])
            q = 0.0
            if note is not None:
                d = pitch_dist(note, ref)
                q = 1.0 if d <= P.diff["full"] else 0.5 if d <= P.diff["half"] else 0.0
            P.total += dt
            P.hit += q * dt
            if q == 1:
                P.sung[round(note)] += 1
            if li >= 0:
                P.line_tot += dt
                P.line_hit += q * dt
            if gold and q:
                P.gold_hit += q * dt
                P.seg_hit[seg["t0"]] = P.seg_hit.get(seg["t0"], 0.0) + q * dt
            out.append({"q": q, "gold": gold})
        return out

    def close_line(self, li: int) -> list[dict[str, Any]]:
        """Al terminar una línea: cómo le salió a cada uno de los que la cantaban."""
        out = []
        if not 0 <= li < len(self.lines):
            return out
        for k in self.own[li]:
            P = self.p[k]
            tot, hit = P.line_tot, P.line_hit
            P.line_tot = P.line_hit = 0.0
            if self.voiced[li] < 0.5 or tot < 0.3:
                continue
            acc = min(1.0, hit / (tot * P.diff["need"]))
            _, key, label, pts = next(r for r in RATINGS if acc >= r[0])
            P.line_pts += pts
            P.rated += 1
            P.counts[key] += 1
            P.combo = P.combo + 1 if pts >= 0.45 else 0
            P.best_combo = max(P.best_combo, P.combo)
            out.append({"k": k, "key": key, "label": label, "pts": pts, "acc": acc, "combo": P.combo})
        return out

    def score(self, k: int) -> int:
        """0 a 10000: notas 8000 (9000 si no hay doradas) + doradas 1000 + líneas 1000."""
        P = self.p[k]
        need, gold = P.diff["need"], P.gold_all > 0.2
        notes = min(1.0, P.hit / (P.all * need)) if P.all > 0 else 0.0
        lines = min(1.0, P.line_pts / P.lines_all) if P.lines_all else 0.0
        extra = 1000 * min(1.0, P.gold_hit / (P.gold_all * need)) if gold else 0.0
        return round((8000 if gold else 9000) * notes + extra + 1000 * lines)

    def stats(self, k: int) -> dict[str, Any]:
        P = self.p[k]
        mine = [s for s in self.segs if s["gold"] and (k in self.own[s["line"]] if s["line"] >= 0 else self.everyone)]
        got = sum(P.seg_hit.get(s["t0"], 0) >= (s["t1"] - s["t0"]) * 0.5 for s in mine)
        sc = self.score(k)
        return {"score": sc, "accuracy": round(100 * P.hit / P.total) if P.total else 0, "perfect": P.counts["perfect"],
                "great": P.counts["great"], "lines": P.rated, "combo": P.best_combo, "golden": got,
                "goldenTotal": len(mine), "stars": stars(sc), "verdict": verdict(sc), **self.sung_range(k)}

    def sung_range(self, k: int) -> dict[str, float]:
        """Entre qué notas cantó cómodo: sin contar el 5 % de cada punta. Vacío si cantó poco."""
        notes = sorted(self.p[k].sung.elements())
        if len(notes) < 300:  # menos de ~5 segundos afinados no dice nada
            return {}
        return {"lo": notes[int(len(notes) * 0.05)], "hi": notes[int(len(notes) * 0.95)]}


def lane_range(segs: list[dict], key: int = 0) -> tuple[float, float]:
    """Notas de abajo y de arriba del carril, sin contar errores de octava de la referencia."""
    ms = sorted(s["m"] + key for s in segs)
    if not ms:
        return 50, 74
    lo, hi, mid = ms[int(len(ms) * 0.05)] - 2, ms[int(len(ms) * 0.95)] + 2, statistics.median(ms)
    if hi - lo < 14:
        lo, hi = mid - 7, mid + 7
    if hi - lo > 22:
        lo = max(lo, mid - 11)
        hi = lo + 22
    return lo, hi


def best_key(pitch: dict | None, lo: float, hi: float) -> int | None:
    """Cuánto subir o bajar el tema para que le quede cómodo a alguien que canta entre `lo` y `hi`. Se puede cantar una
    octava arriba o abajo del original, así que alcanza con mover menos de media octava. None si no se sabe."""
    ms = sorted(s["m"] for s in note_segments(pitch) for _ in range(max(1, round((s["t1"] - s["t0"]) / 0.1))))
    if len(ms) < 30 or hi - lo < 3:
        return None
    a, b = ms[int(len(ms) * 0.05)], ms[int(len(ms) * 0.95)]

    def cost(k: int) -> float:
        def off(o: int) -> float:  # lo que se pasa por arriba cuesta el doble: es lo que hace gritar
            return 2 * max(0.0, b + k + o - hi) + max(0.0, lo - a - k - o)
        return min(off(o) for o in (-24, -12, 0, 12, 24)) + 0.35 * abs(k)
    return min(range(-6, 7), key=lambda k: (cost(k), abs(k)))


def fold(m: float, ref: float) -> float:
    """La voz se dibuja en la octava más cercana a la nota de referencia."""
    return ref + ((m - ref + 6) % 12 - 6)
