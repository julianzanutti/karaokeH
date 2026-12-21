"""Un tema cortado para un sampler (Simpler/Sampler de Ableton, FL Slicex, MPC, Kontakt, Logic, SP-404...).

Sale una carpeta Sampler con WAV de 24 bits listos para arrastrar a un pad o a un instrumento:
  - Loops/: 2 y 4 compases de cada instrumento, cortados en el 1 del compás. Los que suenan igual se guardan una vez.
  - Golpes/: bombo, redoblante y hi-hat sueltos, los más fuertes y limpios.
  - Notas/: notas del bajo, una por altura, con la nota en el nombre.
  - Frases/: la voz, línea por línea de la letra.
  - Bajo.sfz y Bateria.sfz: el instrumento ya armado, para los que leen SFZ.

Además del nombre, cada archivo lleva adentro lo que los samplers buscan: el punto de repetición y la nota (bloque
«smpl») y el tempo y los pulsos del loop (bloque «acid»). Al que no los entiende no le molestan.
"""
from __future__ import annotations

import re
import shutil
import struct
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import sonido
from . import teoria as K

SR = sonido.SR
MAX_LOOPS = 8  # por instrumento
MAX_PHRASES = 24
HITS = 4  # golpes por pieza
SILENCE = 2e-3


# ---------------------------------------------------------------- WAV con datos para samplers
def _smpl(note: int, loop: tuple[int, int] | None) -> bytes:
    head = struct.pack("<9I", 0, 0, round(1e9 / SR), note, 0, 0, 0, 1 if loop else 0, 0)
    return head + (struct.pack("<6I", 0, 0, loop[0], loop[1], 0, 0) if loop else b"")


def _acid(beats: int, bpm: float, meter: int, note: int | None) -> bytes:
    """beats = 0: un golpe o una nota suelta (no se estira con el tempo del proyecto)."""
    flags = (0x04 if beats else 0x01) | (0x02 if note is not None else 0)
    return struct.pack("<IHHfIHHf", flags, 60 if note is None else note, 0x8000, 0.0, beats, 4, meter, bpm)


def write(path: Path, x: np.ndarray, note: int | None = None, beats: int = 0, bpm: float = 0.0, meter: int = 4) -> None:
    """(canales, muestras) -> WAV de 24 bits con los bloques smpl y acid al final."""
    import soundfile as sf

    tmp = path.with_suffix(".tmp")
    sf.write(str(tmp), np.clip(x.T, -1.0, 1.0), SR, format="WAV", subtype="PCM_24")
    raw = tmp.read_bytes()
    raw += b"\0" * (len(raw) % 2)
    loop = (0, x.shape[1] - 1) if beats else None
    for name, body in ((b"smpl", _smpl(60 if note is None else note, loop)), (b"acid", _acid(beats, bpm, meter, note))):
        raw += name + struct.pack("<I", len(body)) + body
    tmp.write_bytes(raw[:4] + struct.pack("<I", len(raw) - 8) + raw[8:])
    tmp.replace(path)


def _fade(x: np.ndarray, start: float = 0.002, end: float = 0.004) -> np.ndarray:
    """Bordes suaves para que no haga clic."""
    x = x.copy()
    a, b = min(x.shape[1] // 2, int(start * SR)), min(x.shape[1] // 2, int(end * SR))
    if a:
        x[:, :a] *= np.linspace(0, 1, a, dtype=np.float32)
    if b:
        x[:, -b:] *= np.linspace(1, 0, b, dtype=np.float32)
    return x


def _loud(x: np.ndarray, peak: float = 0.89) -> np.ndarray:
    """Al mismo volumen todos los golpes y notas (-1 dB de pico)."""
    top = float(np.abs(x).max()) if x.size else 0.0
    return x * (peak / top) if top > 1e-4 else x


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x ** 2))) if x.size else 0.0


# ---------------------------------------------------------------- loops
def steady(beats: list[float], i: int, n: int) -> tuple[float, float]:
    """(dónde empieza, cuánto dura un pulso) entre los pulsos i e i + n, con una recta por los pulsos de alrededor:
    cada pulso detectado baila ~10-20 ms y en un loop eso se escucha como un tropezón en cada vuelta."""
    lo, hi = max(0, i - 4), min(len(beats), i + n + 5)
    k = np.arange(lo, hi)
    per, zero = np.polyfit(k, np.asarray(beats[lo:hi]), 1)
    return float(zero + per * i), float(per)


def _quiet_start(mono: np.ndarray, at: int) -> int:
    """El punto más callado en los 25 ms antes del 1: así el loop no arranca con el golpe ya empezado."""
    w, back = int(0.002 * SR), int(0.025 * SR)
    if at < back + w:
        return max(0, at)
    seg = mono[at - back - w: at] ** 2
    e = np.convolve(seg, np.ones(w), "valid")
    return at - back + int(np.argmin(e[: back + 1]))


def _print(x: np.ndarray, steps: int) -> np.ndarray:
    """La huella de un pedazo: energía por banda en cada paso, para saber si dos loops son el mismo."""
    edges = np.geomspace(40, 12000, 13)
    out = []
    for part in np.array_split(x, steps):
        p = np.abs(np.fft.rfft(part * np.hanning(len(part)))) ** 2
        f = np.fft.rfftfreq(len(part), 1 / SR)
        out.append([np.log10(1e-5 + p[(f >= a) & (f < b)].sum() / len(part)) for a, b in zip(edges, edges[1:])])
    v = np.asarray(out)
    v = (v - v.mean()).ravel()
    return v / (np.linalg.norm(v) + 1e-9)


def loops(x: np.ndarray, beats: list[float], down: int, meter: int, bars: int, top: int = MAX_LOOPS,
          same: float = 0.93) -> list[dict[str, Any]]:
    """Los loops distintos de una pista: primero los que más se repiten en el tema. {x, bpm, bar, times}"""
    n = bars * meter
    mono = x.mean(0)
    cand = []
    for i in range(down, len(beats) - n, n):
        t, per = steady(beats, i, n)
        size = int(round(per * n * SR))
        a = _quiet_start(mono, int(round(t * SR)))
        if a + size > len(mono):
            break
        cand.append({"a": a, "size": size, "bpm": 60 / per, "bar": (i - down) // meter + 1, "rms": _rms(mono[a:a + size])})
    if not cand:
        return []
    floor = max(SILENCE, 0.3 * float(np.percentile([c["rms"] for c in cand], 80)))
    groups: list[list[dict]] = []
    for c in cand:
        if c["rms"] < floor:
            continue
        seg = mono[c["a"]: c["a"] + c["size"]]
        # medio loop en silencio (entra o sale un instrumento) no sirve para repetir
        if min(_rms(p) for p in np.array_split(seg, bars)) < 0.35 * c["rms"]:
            continue
        c["fp"] = _print(seg, n * 4)
        g = next((g for g in groups if float(g[0]["fp"] @ c["fp"]) > same), None)
        g.append(c) if g else groups.append([c])
    groups.sort(key=lambda g: (-len(g), -max(c["rms"] for c in g)))
    out = []
    for g in groups[:top]:
        c = max(g, key=lambda c: c["rms"])
        out.append({"x": _fade(x[:, c["a"]: c["a"] + c["size"]]), "bpm": c["bpm"], "bar": c["bar"], "times": len(g)})
    return sorted(out, key=lambda o: o["bar"])


# ---------------------------------------------------------------- golpes de batería
def one_shots(x: np.ndarray, hits: dict[int, list[tuple[float, float]]], want: int = HITS) -> dict[int, list[np.ndarray]]:
    """Los golpes más fuertes y más solos de cada pieza, del ataque hasta que cae (o hasta el golpe que sigue)."""
    from .daw import GM_HAT, GM_KICK, GM_SNARE

    mono = x.mean(0)
    band = {GM_KICK: (25, 160), GM_SNARE: (180, 6000), GM_HAT: (6000, 18000)}
    longest = {GM_KICK: 0.5, GM_SNARE: 0.6, GM_HAT: 0.35}
    every = np.array(sorted(t for v in hits.values() for t, _ in v))
    out: dict[int, list[np.ndarray]] = {}
    for note, found in hits.items():
        others = np.array(sorted(t for k, v in hits.items() if k != note and k != GM_HAT for t, _ in v))
        scored = []
        for t, v in found:
            after = every[every > t + 0.05]
            room = float(after[0] - t) if len(after) else 1.0
            clash = len(others) and np.min(np.abs(others - t)) < 0.05
            at = int(t * SR)
            seg = mono[at: at + int(0.08 * SR)]
            if len(seg) < 1000:
                continue
            p = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
            f = np.fft.rfftfreq(len(seg), 1 / SR)
            lo, hi = band[note]
            pure = float(p[(f >= lo) & (f < hi)].sum() / (p.sum() + 1e-12))
            scored.append(((v + 0.6 * min(1.0, room / 0.25) + 0.8 * pure) * (0.4 if clash else 1), t, room))
        scored.sort(reverse=True)
        for _, t, room in scored[:want]:
            # el detector mira ventanas de 23 ms: el ataque de verdad se busca en la onda
            a = max(0, int((t - 0.015) * SR))
            head = np.abs(mono[a: a + int(0.06 * SR)])
            start = a + max(0, int(np.argmax(head > 0.12 * head.max())) - int(0.002 * SR))
            size = int(min(longest[note], max(0.09, room - 0.01)) * SR)
            seg = x[:, start: start + size]
            if seg.shape[1] > 1000 and _rms(seg) > SILENCE:
                out.setdefault(note, []).append(_loud(_fade(seg, 0.0005, min(0.06, size / SR * 0.3))))
    return out


# ---------------------------------------------------------------- notas del bajo
def bass_samples(x: np.ndarray, notes: list[tuple[float, float, int, float]]) -> dict[int, np.ndarray]:
    """Una nota larga y clara por altura."""
    best: dict[int, tuple[float, float, float]] = {}
    top = max((n[3] for n in notes), default=1.0) or 1.0
    for t0, t1, p, loud in notes:
        if t1 - t0 < 0.3:
            continue
        score = min(1.5, t1 - t0) + loud / top
        if p not in best or score > best[p][0]:
            best[p] = (score, t0, t1)
    out = {}
    for p, (_, t0, t1) in sorted(best.items()):
        a = max(0, int((t0 - 0.02) * SR))
        seg = x[:, a: a + int(min(3.0, t1 - t0 + 0.02) * SR)]
        if _rms(seg) > SILENCE:
            out[p] = _loud(_fade(seg, 0.003, 0.05))
    return out


def note_name(midi: int) -> str:
    """60 = C3, como lo escriben Ableton, Logic y FL... con # (los samplers no leen bemoles)."""
    return f"{K.SHARP[midi % 12]}{midi // 12 - 2}"


# ---------------------------------------------------------------- frases de la voz
def phrases(x: np.ndarray, lines: list[dict], offset: float, top: int = MAX_PHRASES) -> list[tuple[str, np.ndarray]]:
    from .lyrics import norm

    seen: set[str] = set()
    out = []
    for i, ln in enumerate(lines):
        text = " ".join((ln.get("text") or "").split())
        words = [w for w in ln.get("words") or [] if "start" in w]
        key = norm(text)
        if not key or key in seen:
            continue
        t0 = float(words[0]["start"] if words else ln["start"]) + offset
        t1 = float(ln["end"]) + offset
        if not 0.4 <= t1 - t0 <= 15:
            continue
        after = float(lines[i + 1]["start"]) + offset if i + 1 < len(lines) else t1 + 1
        a, b = max(0, int((t0 - 0.06) * SR)), int(min(t1 + 0.35, max(t1, after - 0.05)) * SR)
        seg = x[:, a:b]
        if seg.shape[1] < SR // 3 or _rms(seg) < 2 * SILENCE:
            continue
        seen.add(key)
        out.append((text, _fade(seg, 0.01, 0.08)))
        if len(out) >= top:
            break
    return out


# ---------------------------------------------------------------- SFZ
def bass_sfz(files: dict[int, str]) -> str:
    keys = sorted(files)
    out = ["// Bajo del tema, separado con KaraokeH", "<group> ampeg_release=0.12"]
    for i, k in enumerate(keys):  # cada nota cubre hasta la mitad de camino a la vecina
        lo = 0 if i == 0 else (keys[i - 1] + k) // 2 + 1
        hi = 127 if i == len(keys) - 1 else (k + keys[i + 1]) // 2
        out.append(f"<region> sample={files[k]} lokey={lo} hikey={hi} pitch_keycenter={k}")
    return "\n".join(out) + "\n"


def drum_sfz(files: dict[int, list[str]]) -> str:
    out = ["// Batería del tema, separada con KaraokeH: bombo en C1, redoblante en D1, hi-hat en F#1", ]
    for note, names in sorted(files.items()):  # los golpes de la misma pieza se turnan: suena menos a máquina
        out.append(f"<group> loop_mode=one_shot seq_length={len(names)} key={note}")
        out += [f"<region> sample={n} seq_position={i + 1}" for i, n in enumerate(names)]
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- todo junto
PIECES = {36: "Bombo", 38: "Redoblante", 42: "Hi-hat"}
LOOPED = {"drums": ("Bateria", 2, 0.95), "bass": ("Bajo", 4, 0.93), "other": ("Guitarras y teclados", 4, 0.93),
          "backing": ("Coros", 4, 0.93), "instrumental": ("Banda", 4, 0.93)}


def _bpm(v: float) -> str:
    return f"{v:.1f}".rstrip("0").rstrip(".")


def _file(text: str, size: int = 40) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f¿¡.,;!]', "", text).strip()
    return text if len(text) <= size else text[:size].rsplit(" ", 1)[0]


def export(folder: Path, out: Path, name: str, data: dict | None, lines: list[dict], offset: float,
           say: Callable[[float, str], None] | None = None) -> list[str]:
    """Arma la carpeta Sampler y devuelve los renglones para el LEEME."""
    from . import daw

    say = say or (lambda p, m: None)
    stems = folder / "stems"
    # se arma aparte y se cambia entera al final: si se corta, no queda una mezcla de la exportación vieja y la nueva
    tmp = out.with_name(out.name + ".armando")
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    data = data or {}
    beats, down, meter = data.get("beats") or [], int(data.get("downbeat") or 0), int(data.get("meter") or 4)
    count = {"Loops": 0, "Golpes": 0, "Notas": 0, "Frases": 0}

    def put(kind: str, fname: str, x: np.ndarray, **more: Any) -> str:
        (tmp / kind).mkdir(exist_ok=True)
        write(tmp / kind / f"{fname}.wav", x, **more)
        count[kind] += 1
        return f"{kind}/{fname}.wav"

    have = [s for s in LOOPED if (stems / f"{s}.flac").exists()]
    if "drums" in have and "instrumental" in have:
        have.remove("instrumental")
    try:
        for k, stem in enumerate(have):
            label, bars, same = LOOPED[stem]
            say(0.8 * k / len(have), f"Cortando loops: {daw.STEM_NAMES[stem]}")
            x = sonido.read(stems / f"{stem}.flac")
            if len(beats) > bars * meter:
                for lp in loops(x, beats, down, meter, bars, same=same):
                    put("Loops", f"{label} compas {lp['bar']:03d} - {bars} compases - {_bpm(lp['bpm'])} bpm", lp["x"],
                        beats=bars * meter, bpm=lp["bpm"], meter=meter)
            if stem == "drums":
                say(0.8 * (k + 0.6) / len(have), "Buscando los mejores golpes de la batería")
                files: dict[int, list[str]] = {}
                for note, hits in one_shots(x, daw.drum_hits(x)).items():
                    for i, h in enumerate(hits):
                        files.setdefault(note, []).append(put("Golpes", f"{PIECES[note]} {i + 1}", h, note=note))
                if files:
                    (tmp / "Bateria.sfz").write_text(drum_sfz(files), encoding="utf-8")
            elif stem == "bass":
                say(0.8 * (k + 0.6) / len(have), "Buscando las mejores notas del bajo")
                notes = {p: put("Notas", f"Bajo {note_name(p)}", h, note=p)
                         for p, h in bass_samples(x, daw.bass_notes(x)).items()}
                if notes:
                    (tmp / "Bajo.sfz").write_text(bass_sfz(notes), encoding="utf-8")
        voice = next((stems / f"{s}.flac" for s in ("lead", "vocals") if (stems / f"{s}.flac").exists()), None)
        if voice and lines:
            say(0.85, "Cortando la voz por frases")
            for i, (text, x) in enumerate(phrases(sonido.read(voice), lines, offset)):
                put("Frases", f"{i + 1:02d} {_file(text)}".strip(), x)
        shutil.rmtree(out, ignore_errors=True)
        tmp.replace(out)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    say(1.0, "Listo")
    what = {"Loops": f"loops de 2 y 4 compases, cortados en el 1, con el tempo de cada uno en el nombre",
            "Golpes": "golpes de bombo, redoblante y hi-hat, uno por pad",
            "Notas": "notas del bajo con su nombre (C3 = Do central)",
            "Frases": "frases de la voz, una por línea de la letra"}
    txt = ["Carpeta Sampler (para Simpler, Slicex, MPC, Kontakt, SP-404...):"]
    txt += [f"  · {k}: {n} {what[k]}." for k, n in count.items() if n]
    if (out / "Bajo.sfz").exists() or (out / "Bateria.sfz").exists():
        txt.append("  · Los .sfz arman el bajo y la batería como instrumentos (sforzando, TX16Wx, Kontakt con conversor...).")
    txt += ["  Los loops llevan adentro el tempo y el punto de repetición; las notas y los golpes, su tecla.",
            "  Salen de la mezcla original separada con IA: pueden traer un resto de los otros instrumentos.",
            "  Para publicar música con pedazos de un tema ajeno hace falta el permiso de sus dueños."]
    return txt
