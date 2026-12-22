"""Llevar un tema a cualquier DAW (Ableton Live, FL Studio, Logic, Reaper, Cubase, GarageBand...).

Lo principal son LAS PISTAS SEPARADAS (stems): sale una carpeta con
  - cada pista en WAV de 24 bits: voz principal, coros, batería, bajo, guitarras y teclados,
  - si se pide, además un MIDI por instrumento (melodía de la voz con la letra, acordes, bajo, batería) y uno con
    todo junto,
  - si se pide, una carpeta Sampler con loops, golpes y notas sueltas (sampler.py),
  - LEEME.txt con el tempo y cómo abrirlo.

Para que sea estable en cualquier DAW todo va a TEMPO FIJO (el del tema) y arranca con silencio hasta que el primer
"1" del compás cae justo en el compás 2: se arrastran todos los archivos al principio del proyecto, se pone ese tempo
y la grilla coincide con la música sin tocar nada. Los MIDI se escriben en segundos reales (no se corren aunque el
baterista apure un poco); si el DAW no lee el tempo del MIDI, igual quedan en su lugar con el tempo del proyecto.

Qué se saca de dónde:
  - melodía: las notas de la voz que ya usa el puntaje (pitch.json), cortadas en cada palabra de la letra alineada;
  - acordes: los del cifrado acomodado al audio (acordes.json), en una posición cómoda de piano;
  - bajo: la pista de bajo separada, nota por nota (mismo seguidor de notas que la voz, en el registro del bajo);
    si no hay pista de bajo, la fundamental de cada acorde;
  - batería: golpes de bombo, redoblante y hi-hat detectados en la pista de batería (General MIDI, canal 10).
"""
from __future__ import annotations

import json
import re
import struct
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import sonido
from . import teoria as K
from .correcciones import load as acordes_de

PPQ = 480
STEM_NAMES = {"lead": "Voz principal", "vocals": "Voz", "backing": "Coros", "drums": "Batería", "bass": "Bajo",
              "other": "Guitarras y teclados", "instrumental": "Banda"}
GM_KICK, GM_SNARE, GM_HAT = 36, 38, 42
WEAK_KICK = 0.35  # por debajo de esta fuerza, un "bombo" es casi siempre el bajo o el redoblante que se cuela


# ---------------------------------------------------------------- MIDI (archivo estándar, sin librerías)
def _vlq(n: int) -> bytes:
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def _meta(kind: int, data: bytes) -> bytes:
    return bytes([0xFF, kind]) + _vlq(len(data)) + data


def _text(s: str) -> bytes:
    return s.encode("latin-1", "replace")  # los DAW viejos no leen UTF-8 en los textos del MIDI


class Track:
    def __init__(self, name: str, channel: int = 0, program: int | None = None):
        self.name, self.ch = name, channel
        self.ev: list[tuple[int, int, bytes]] = []  # (tick, orden, bytes): en el mismo tick, primero se apaga
        self.ev.append((0, 0, _meta(0x03, _text(name))))
        if program is not None and channel != 9:
            self.ev.append((0, 1, bytes([0xC0 | channel, program])))

    def note(self, t0: int, t1: int, pitch: int, vel: int = 90) -> None:
        if t1 <= t0 or not 0 <= pitch <= 127:
            return
        self.ev.append((t0, 3, bytes([0x90 | self.ch, pitch, max(1, min(127, vel))])))
        self.ev.append((t1, 2, bytes([0x80 | self.ch, pitch, 0])))

    def meta(self, t: int, kind: int, text: str) -> None:
        self.ev.append((t, 1, _meta(kind, _text(text))))

    def raw(self, t: int, data: bytes) -> None:
        self.ev.append((t, 1, data))

    @property
    def notes(self) -> int:
        return sum(1 for e in self.ev if e[2][0] & 0xF0 == 0x90)

    def chunk(self) -> bytes:
        parts, last = [], 0
        for t, _, data in sorted(self.ev, key=lambda e: (e[0], e[1])):
            parts.append(_vlq(t - last) + data)
            last = t
        parts.append(_vlq(0) + _meta(0x2F, b""))
        body = b"".join(parts)
        return b"MTrk" + struct.pack(">I", len(body)) + body


def write_midi(path: Path, tracks: list[Track]) -> None:
    head = b"MThd" + struct.pack(">IHHH", 6, 1 if len(tracks) > 1 else 0, len(tracks), PPQ)
    path.write_bytes(head + b"".join(t.chunk() for t in tracks))


# ---------------------------------------------------------------- tiempo
class Clock:
    """Segundos del tema -> ticks a tempo fijo, con el corrimiento que pone el primer 1 en el compás 2."""

    def __init__(self, bpm: float, first_down: float | None, meter: int = 4):
        self.meter = meter
        self.bpm = float(bpm) if bpm and 40 <= bpm <= 240 else 120.0
        self.beat = 60.0 / self.bpm
        bar = meter * self.beat
        if first_down is None:
            self.pad = 0.0
        else:  # silencio al principio para que el primer 1 caiga en un compás entero (y quede un compás de aire)
            self.pad = (bar - (first_down % bar)) % bar
            if first_down + self.pad < bar:
                self.pad += bar

    def tick(self, sec: float) -> int:
        return max(0, int(round((sec + self.pad) / self.beat * PPQ)))

    def tempo_track(self, title: str) -> Track:
        tr = Track(title)
        tr.raw(0, _meta(0x51, struct.pack(">I", int(round(60_000_000 / self.bpm)))[1:]))
        tr.raw(0, _meta(0x58, bytes([self.meter, 2, 24, 8])))
        return tr


# ---------------------------------------------------------------- cada instrumento
def melody(pitch: dict | None, lines: list[dict], clock: Clock) -> Track:
    tr = Track("Melodía (voz)", 0, 53)  # "Voice Oohs": se escucha como una voz
    if not pitch:
        return tr
    hop = float(pitch.get("hop") or 0.02)
    midi = np.asarray(pitch.get("midi") or [], dtype=float) / 10.0
    if not len(midi):
        return tr
    semis = np.where(midi > 0, np.round(midi), 0).astype(int)
    words = sorted(w["start"] for ln in lines for w in ln.get("words") or [] if "start" in w)
    cut = np.zeros(len(semis), bool)  # cada palabra empieza una nota nueva aunque repita la altura
    for w in words:
        i = int(round(w / hop))
        if 0 < i < len(cut):
            cut[i] = True
    i, n = 0, len(semis)
    while i < n:
        if semis[i] == 0:
            i += 1
            continue
        j = i + 1
        while j < n and semis[j] == semis[i] and not cut[j]:
            j += 1
        if (j - i) * hop >= 0.06:
            tr.note(clock.tick(i * hop), clock.tick(j * hop), int(semis[i]), 96)
        i = j
    for ln in lines:  # la letra, palabra por palabra (los DAW que la muestran la ponen sobre las notas)
        ws = ln.get("words") or []
        for k, w in enumerate(ws):
            if "start" in w and w.get("w"):
                tr.meta(clock.tick(w["start"]), 0x05, w["w"] + ("\r" if k == len(ws) - 1 else " "))
    return tr


def chords(data: dict | None, clock: Clock) -> Track:
    tr = Track("Acordes", 1, 0)
    for s in (data or {}).get("chords") or []:
        if s["n"] in ("N", "—"):
            continue
        keys = K.piano(s["n"])
        if not keys:
            continue
        t0, t1 = clock.tick(s["t"]), clock.tick(s["e"])
        tr.meta(t0, 0x01, s["n"])
        for k in keys:
            tr.note(t0, t1, 60 + k, 72)
    return tr


def roots(data: dict | None, clock: Clock) -> Track:
    tr = Track("Bajo (fundamental)", 2, 33)
    for s in (data or {}).get("chords") or []:
        b = K.bass_note(s["n"]) if s["n"] not in ("N", "—") else None
        if b is not None:
            tr.note(clock.tick(s["t"]), clock.tick(s["e"]), 36 + b % 12, 90)
    return tr


def bass_notes(x: np.ndarray) -> list[tuple[float, float, int, float]]:
    """Las notas del bajo en su pista separada: (desde, hasta, nota MIDI, volumen). Vacío si casi no se oye."""
    from .ia import notas

    y = sonido.mono16k(x)
    if len(y) < 16000 or float(np.sqrt(np.mean(y ** 2))) < 1e-3:
        return []
    midi, clar = notas.track(y, 16000, fmin=35.0, fmax=400.0)
    hop = notas.HOP_S
    win = int(16000 * hop)
    n = len(midi)
    pad = np.pad(y, (0, win * (n + 1) - len(y))) if len(y) < win * (n + 1) else y
    rms = np.sqrt(np.mean(pad[: win * n].reshape(n, win) ** 2, 1))
    loud = rms > max(1e-4, float(np.percentile(rms[rms > 0], 35)) if np.any(rms > 0) else 1e-4)
    m = notas.smooth(midi, loud & (clar > 0.45)) / 10.0
    semis = np.where(m > 0, np.round(m), 0).astype(int)
    # ataques: subidas bruscas de volumen cortan la nota aunque repita (el bajista toca negras en la misma nota)
    rise = np.zeros(n, bool)
    rise[1:] = (rms[1:] > rms[:-1] * 1.8) & loud[1:]
    # un cuadro suelto (20 ms) que se pierde no parte en dos a la nota que sigue sonando. Si después de él vuelve a subir
    # el volumen es una nota nueva: medido en temas de verdad, esas caen en la grilla y las otras en cualquier lado
    for i in np.flatnonzero((semis[2:] == semis[:-2]) & (semis[2:] > 0) & (semis[1:-1] != semis[2:])) + 1:
        if rms[i:i + 4].max() < 1.5 * rms[i - 1:i + 1].min():
            semis[i] = semis[i - 1]
    out = []
    i = 0
    while i < n:
        if semis[i] == 0:
            i += 1
            continue
        j = i + 1
        while j < n and semis[j] == semis[i] and not rise[j]:
            j += 1
        if (j - i) * hop >= 0.07:  # las de tres cuadros son pasajes entre notas: su altura es puro azar
            p = int(semis[i])
            while p > 60:  # el seguidor a veces engancha el armónico: el bajo vive abajo
                p -= 12
            out.append((i * hop, j * hop, p, float(rms[i:j].max())))
        i = j
    return out


def bass_line(path: Path, clock: Clock, data: dict | None) -> Track:
    """El bajo nota por nota desde la pista separada; si casi no se oye, las fundamentales de los acordes."""
    tr = Track("Bajo", 2, 33)
    for t0, t1, p, loud in bass_notes(sonido.read(path)):
        tr.note(clock.tick(t0), clock.tick(t1), p, int(60 + 60 * min(1.0, loud * 8)))
    return tr if tr.notes >= 8 else roots(data, clock)


def _window(x: np.ndarray, size: int) -> np.ndarray:
    """Ventanas centradas de `size` cuadros, con los bordes espejados (como scipy.ndimage, que no viene instalado)."""
    h = size // 2
    return np.lib.stride_tricks.sliding_window_view(np.pad(x, (h, size - 1 - h), mode="symmetric"), size)


def _local_max(x: np.ndarray, size: int) -> np.ndarray:
    return _window(x, size).max(1)


def _local_mean(x: np.ndarray, size: int) -> np.ndarray:
    return _window(x, size).mean(1)


def drum_hits(x: np.ndarray) -> dict[int, list[tuple[float, float]]]:
    """Bombo, redoblante y hi-hat: subidas de energía por banda en la pista de batería (pico local de ±30 ms por
    encima del promedio de ±100 ms). Medido con la grilla de pulsos del tema: los golpes fuertes caen en el tiempo o
    el contratiempo; los suaves salen con poca fuerza (como notas fantasma)."""
    x = x.mean(0)
    sr, n_fft, hop = sonido.SR, 1024, 441  # 10 ms
    if len(x) < n_fft * 4:
        return {}
    frames = np.lib.stride_tricks.sliding_window_view(x, n_fft)[::hop]
    win = np.hanning(n_fft).astype(np.float32)
    lg = np.concatenate([np.log1p(100 * np.abs(np.fft.rfft(frames[i:i + 1024] * win, axis=1))).astype(np.float32)
                         for i in range(0, len(frames), 1024)])
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    hits: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for lo, hi, note, delta in ((30, 150, GM_KICK, 0.35), (200, 5000, GM_SNARE, 0.3), (7000, 16000, GM_HAT, 0.25)):
        sel = (freqs >= lo) & (freqs < hi)
        flux = np.maximum(0, np.diff(lg[:, sel], axis=0, prepend=lg[:1, sel])).mean(1)
        flux /= float(np.percentile(flux, 99)) + 1e-9
        peak = np.flatnonzero((flux == _local_max(flux, 7)) & (flux > _local_mean(flux, 21) + delta))
        keep, last = [], -99
        for i in peak:
            if i - last >= 8:  # no más de un golpe cada 80 ms por pieza
                keep.append(i)
                last = i
        idx = np.array(keep, int)
        hits[note] = idx, flux[idx] if len(idx) else np.zeros(0)
    kick, force = hits[GM_KICK]
    kick = kick[force >= WEAK_KICK * float(np.percentile(force, 95))] if len(kick) else kick
    out: dict[int, list[tuple[float, float]]] = {}
    for note, (idx, val) in hits.items():
        if not len(idx):
            continue
        top = float(np.percentile(val, 95)) or 1.0
        mid = float(np.median(val))
        for i, v in zip(idx, val):
            if note == GM_SNARE and len(kick) and np.min(np.abs(kick - i)) <= 3 and v < 1.5 * mid:
                continue  # el bombo se cuela en la banda del redoblante: solo si el golpe es claramente propio
            # el golpe se nota cuando llega al medio de la ventana
            out.setdefault(note, []).append(((i * hop + n_fft / 2) / sr, min(1.0, float(v) / top)))
    return out


def drums(path: Path, clock: Clock) -> Track:
    tr = Track("Batería", 9)
    for note, hits in drum_hits(sonido.read(path)).items():
        for t, v in hits:
            tr.note(clock.tick(t), clock.tick(t + 0.08), note, int(40 + 87 * v))
    return tr


def markers(tr: Track, data: dict | None, clock: Clock, offset: float = 0.0) -> None:
    """Las partes del tema (Intro, Estrofa, Estribillo...) como marcadores del proyecto."""
    from .app.musico import section_name

    for ln in ((data or {}).get("sheet") or {}).get("lines") or []:
        if ln.get("kind") == "section" and ln.get("t") is not None:
            tr.meta(clock.tick(float(ln["t"]) + offset), 0x06, section_name(ln.get("text") or ""))


# ---------------------------------------------------------------- audio
def write_wav24(path: Path, x: np.ndarray, sr: int = sonido.SR) -> None:
    """(canales, muestras) float -> WAV de 24 bits (lo abre cualquier DAW)."""
    import soundfile as sf

    tmp = path.with_suffix(".tmp")
    sf.write(str(tmp), np.clip(x.T, -1.0, 1.0), sr, format="WAV", subtype="PCM_24")
    tmp.replace(path)


def safe_name(s: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", s).strip(" .")
    return s[:80] or "Tema"


# ---------------------------------------------------------------- todo junto
def export(folder: Path, out_root: Path, song: dict[str, Any], midi: bool = False,
           sampler: bool = False, say: Callable[[float, str], None] | None = None) -> Path:
    """Las pistas separadas (siempre) y, si se piden, los MIDI y la carpeta para el sampler. Devuelve la carpeta."""
    say = say or (lambda p, m: None)

    def load(name: str) -> Any:
        p = folder / name
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None
        except (OSError, ValueError):
            return None

    stems = folder / "stems"
    if not stems.exists():
        raise RuntimeError("El tema todavía no tiene las pistas separadas")
    acordes, pitch, lyr = acordes_de(folder), load("pitch.json"), load("lyrics.json") or {}
    lines = lyr.get("lines") or []
    beats = (acordes or {}).get("beats") or []
    down = int((acordes or {}).get("downbeat") or 0)
    first = beats[down] if beats and down < len(beats) else None
    meter = int((acordes or {}).get("meter") or 4)
    clock = Clock(float((acordes or {}).get("bpm") or 0), first, meter)
    artist, track = song.get("artist") or "", song.get("track") or song.get("title") or "Tema"
    title = f"{artist} - {track}" if artist else track
    bpm_txt = f"{clock.bpm:.2f}".rstrip("0").rstrip(".")
    out = out_root / safe_name(f"{title} ({bpm_txt} bpm)")
    out.mkdir(parents=True, exist_ok=True)

    # ---- las pistas separadas: lo principal
    names: list[str] = []
    have = [p for p in sorted(stems.glob("*.flac"))]
    if not have:
        raise RuntimeError("El tema todavía no tiene las pistas separadas")
    lead = any(p.stem == "lead" for p in have)
    have = [p for p in have if not (lead and p.stem == "vocals")]  # con coros aparte, la voz entera sobra
    pad = int(round(clock.pad * sonido.SR))
    whole = 1.0 if not sampler else 0.6  # hasta dónde llega la barra antes del sampler
    span = (0.55 if midi else 0.97) * whole
    for k, p in enumerate(have):
        say(0.02 + span * k / len(have), f"Guardando la pista: {STEM_NAMES.get(p.stem, p.stem)}")
        x = sonido.read(p)
        if pad:
            x = np.concatenate([np.zeros((x.shape[0], pad), np.float32), x], 1)
        name = f"{safe_name(track)} - {STEM_NAMES.get(p.stem, p.stem)}.wav"
        write_wav24(out / name, x)
        names.append(name)

    # ---- los MIDI: opcionales
    parts: list[tuple[str, Track]] = []
    if midi:
        say(0.6 * whole, "Escribiendo la melodía y los acordes")
        tempo = clock.tempo_track(title)
        markers(tempo, acordes, clock, float(song.get("lyrics_offset") or 0))
        parts = [("Melodia", melody(pitch, lines, clock)), ("Acordes", chords(acordes, clock))]
        say(0.7 * whole, "Sacando las notas del bajo")
        parts.append(("Bajo", bass_line(stems / "bass.flac", clock, acordes) if (stems / "bass.flac").exists()
                      else roots(acordes, clock)))
        say(0.85 * whole, "Sacando los golpes de la batería")
        if (stems / "drums.flac").exists():
            parts.append(("Bateria", drums(stems / "drums.flac", clock)))
        parts = [(n, t) for n, t in parts if t.notes]
        if parts:
            write_midi(out / f"{safe_name(track)} - todo.mid", [tempo] + [t for _, t in parts])
            for n, t in parts:  # uno por instrumento, cada uno con su tempo (para arrastrarlos sueltos)
                write_midi(out / f"{safe_name(track)} - {n}.mid", [clock.tempo_track(title), t])

    # ---- la carpeta para el sampler: opcional
    chops: list[str] = []
    if sampler:
        from . import sampler as S

        chops = S.export(folder, out / "Sampler", safe_name(track), acordes, lines,
                         float(song.get("lyrics_offset") or 0),
                         lambda p, m: say(whole + (0.98 - whole) * p, m))

    key = (acordes or {}).get("key") or ""
    txt = [
        title, "=" * len(title), "",
        f"Tempo: {bpm_txt} bpm ({meter}/4)" + (f" · Tono: {key}" if key else ""),
        "",
        "Cómo abrirlo (Ableton Live, FL Studio, Logic, Reaper, Cubase, GarageBand...):",
        f"  1. Poné el tempo del proyecto en {bpm_txt} bpm.",
        "  2. Arrastrá todos los archivos al principio del proyecto (compás 1).",
        "  3. Listo: el primer tiempo fuerte del tema cae en el compás 2 y la grilla coincide con la música.",
        "",
        "En Ableton Live: apagá «Warp» en las pistas de audio (o dejalo y fijá el tempo del clip en el mismo bpm).",
        "Si el tema se apura o se frena (bandas en vivo), los MIDI siguen pegados al audio: están en segundos reales.",
        "",
        "Pistas separadas (WAV 24 bits, 44,1 kHz, todas del mismo largo):",
    ]
    for n in names:
        txt.append(f"  · {n}")
    if parts:
        txt += ["", "MIDI:",
                "  · «todo.mid»: todos los instrumentos en un solo MIDI (una pista por instrumento) con las partes del",
                "    tema como marcadores."]
        for n, t in parts:
            txt.append(f"  · {n}.mid: {t.name} ({t.notes} notas)")
        txt += ["", "La melodía trae la letra palabra por palabra; los acordes traen su nombre como texto.",
                "Las notas de los MIDI son una guía para tocar o rearmar el tema, no una partitura exacta."]
    if chops:
        txt += ["", *chops]
    txt += ["", "Separado con KaraokeH."]
    (out / "LEEME.txt").write_text("\n".join(txt) + "\n", encoding="utf-8")
    say(1.0, "Listo")
    return out
