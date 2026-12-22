"""Puente con el motor de sonido (motor/motor.cpp -> bin/kmotor.dll). Se usa siempre desde el mismo hilo."""
from __future__ import annotations

import ctypes as C
import json
import random
import sys
import time
from pathlib import Path
from typing import Any, Sequence

GUIDE, BACKING, DRUMS, BASS, OTHER = range(5)
KNOBS = {"guide": GUIDE, "backing": BACKING, "drums": DRUMS, "bass": BASS, "other": OTHER}
# pista -> perilla; si el tema tiene coros separados, lead + backing reemplazan a vocals
STEM_KNOB = {"vocals": GUIDE, "lead": GUIDE, "backing": BACKING, "drums": DRUMS, "bass": BASS, "other": OTHER,
             "instrumental": OTHER}
TUNE = {"off": 0, "soft": 1, "hard": 2}
BANDS = 24
# metrónomo: (agudo del 1, los demás, cuánto dura, forma de onda, volumen)
CLICKS = {"click": (1760.0, 1175.0, 0.045, 0, 0.22), "madera": (1318.0, 880.0, 0.028, 1, 0.3),
          "campana": (2637.0, 1976.0, 0.16, 0, 0.16)}


def _lib() -> C.CDLL:
    name = {"win32": "kmotor.dll", "darwin": "libkmotor.dylib"}.get(sys.platform, "libkmotor.so")
    lib = C.CDLL(str(Path(__file__).parent / "bin" / name))
    f, d, i, s = C.c_float, C.c_double, C.c_int, C.c_char_p
    pi, pf, ps, pd = C.POINTER(i), C.POINTER(f), C.POINTER(s), C.POINTER(d)
    for fn, res, args in (
        ("init", i, []), ("shutdown", None, []), ("devices", i, [i, s, i]), ("output", i, [s]), ("lost", i, []),
        ("latency", d, []), ("rate", i, []), ("load", None, [i, pi, ps]), ("follow", None, [i, pi, ps, d]),
        ("load_state", i, [pf]), ("cancel_load", None, []), ("use", i, [i]), ("unload", None, []),
        ("duration", d, []), ("available", d, []), ("play", None, []), ("pause", None, []), ("state", i, []),
        ("seek", None, [d, d]), ("warp", None, [d, d]),
        ("loop", None, [d, d, d, i]), ("loop_roll", None, [d]), ("lap_tempo", None, [d]), ("laps", i, []),
        ("tempo", d, []), ("rolling", i, []), ("beats", None, [i, pd, C.c_char_p]), ("metro", None, [i, i, f]),
        ("metro_sound", None, [f, f, f, i, f]), ("rec_start", i, [s]), ("rec_stop", d, []), ("rec_seconds", d, []),
        ("tuner", d, [i, pf]), ("position", d, []), ("delay", None, [f]), ("knob", None, [i, f]), ("master", None, [f]),
        ("energy", f, []), ("bands", None, [pf]), ("mic_open", i, [s, i]), ("phone_open", i, []),
        ("phone_push", None, [i, s, i, i]), ("voice_close", None, [i]), ("mic_channels", i, [i]),
        ("voice_gain", None, [i, f]), ("voice_read", i, [i, pf, pf]), ("voice_latency", d, [i]),
        ("voice_underruns", i, [i]), ("fx", None, [f, i, C.c_uint]), ("ref", None, [f]), ("monitor", None, [f, f]),
        ("guard", None, [i, i]), ("howls", i, [pf]), ("preview", None, [i, ps, d, d]), ("preview_stop", None, []),
        ("preview_pos", d, []), ("preview_volume", None, [f]), ("sfx_volume", None, [f]),
        ("tone", None, [f, f, i, f, f, f, f]), ("noise", None, [f] * 6), ("render", None, [pf, i]),
        ("test_analyze", None, []),
    ):
        x = getattr(lib, f"ke_{fn}")
        x.restype, x.argtypes = res, args
    return lib


class Motor:
    def __init__(self) -> None:
        self.k = _lib()
        self.ok = self.k.ke_init() == 0
        self.has_backing = self._pending_backing = False
        self._last: dict[str, float] = {}
        self.sfx_on = True
        self._bands = (C.c_float * BANDS)()

    # ---- dispositivos ----
    def devices(self, capture: bool) -> list[dict[str, Any]]:
        buf = C.create_string_buffer(65536)
        n = self.k.ke_devices(int(capture), buf, len(buf))
        return json.loads(buf.value.decode("utf-8", "replace")) if n >= 0 else []

    def output(self, dev: str = "") -> bool:
        return self.k.ke_output(dev.encode()) > 0 or (bool(dev) and self.k.ke_output(b"") > 0)

    # ---- tema (los tiempos son siempre del tema original) ----
    @staticmethod
    def pick(stems: Sequence[str]) -> list[str]:
        """Qué pistas tocar de las que hay."""
        band = ["drums", "bass", "other"] if "drums" in stems else ["instrumental"]
        return (["lead", "backing"] if "lead" in stems and "backing" in stems else ["vocals"]) + band

    def load(self, folder: Path, names: Sequence[str], ext: str = "flac") -> None:
        self._start(self.k.ke_load, [folder / f"{n}.{ext}" for n in names], names)

    def follow(self, folder: Path, seconds: float) -> None:
        """Pistas que todavía se están separando (PCM que va creciendo)."""
        names = ["vocals", "instrumental"]
        self._start(self.k.ke_follow, [folder / f"{n}.pcm" for n in names], names, seconds)

    def _start(self, fn: Any, paths: list[Path], names: Sequence[str], *more: Any) -> None:
        n = len(paths)
        fn(n, (C.c_int * n)(*(STEM_KNOB[x] for x in names)), (C.c_char_p * n)(*(str(p).encode() for p in paths)), *more)
        self._pending_backing = "backing" in names

    def load_state(self) -> tuple[int, float]:
        p = C.c_float()
        return self.k.ke_load_state(C.byref(p)), p.value

    def use(self, keep: bool = False) -> bool:
        if self.k.ke_use(int(keep)) != 0:
            return False
        self.has_backing = self._pending_backing
        return True

    def unload(self) -> None:
        self.k.ke_cancel_load()
        self.k.ke_unload()

    @property
    def duration(self) -> float:
        return self.k.ke_duration()

    @property
    def available(self) -> float:
        return self.k.ke_available()

    @property
    def position(self) -> float:
        return self.k.ke_position()

    @property
    def tempo(self) -> float:
        return self.k.ke_tempo()

    @property
    def rolling(self) -> bool:
        """En la cuenta previa: suenan los golpes y todavía no la música."""
        return bool(self.k.ke_rolling())

    @property
    def playing(self) -> bool:
        return bool(self.k.ke_state() & 1)

    @property
    def ended(self) -> bool:
        return bool(self.k.ke_state() & 2)

    @property
    def waiting(self) -> bool:
        return bool(self.k.ke_state() & 4)

    def play(self) -> None:
        self.k.ke_play()

    def pause(self) -> None:
        self.k.ke_pause()

    def seek(self, t: float, roll: float = 0.0) -> None:
        self.k.ke_seek(max(0.0, t), roll)

    def warp(self, key: float = 0.0, tempo: float = 1.0) -> None:
        """Tono (semitonos, con decimales) y velocidad, al instante."""
        self.k.ke_warp(key, tempo)

    def beats(self, grid: Sequence[float], down: int = 0, meter: int = 4) -> None:
        """Los pulsos del tema (musico.grid) para el metrónomo y las cuentas; en el medio de cada dos, la corchea."""
        t, kind = [], bytearray()
        for i, b in enumerate(grid):
            t += [b, b + (grid[i + 1] - b if i + 1 < len(grid) else b - grid[i - 1]) / 2]
            kind += bytes((1 if (i - down) % meter == 0 else 0, 2))
        self.k.ke_beats(len(t), (C.c_double * len(t))(*t) if t else None, bytes(kind) or None)

    def metro(self, on: bool, eighths: bool = False, volume: float = 0.7, sound: str = "click") -> None:
        self.k.ke_metro_sound(*CLICKS.get(sound, CLICKS["click"]))
        self.k.ke_metro(int(on), int(eighths), volume)

    def loop(self, a: float = 0.0, b: float = 0.0, roll: float = 0.0, ask: bool = False) -> None:
        """Repetir de a hasta b, con `roll` segundos de cuenta antes de cada vuelta. Sin nada: no repetir."""
        self.k.ke_loop(a, b, roll, int(ask))

    @property
    def laps(self) -> int:
        return self.k.ke_laps()

    def mix(self, o: dict[str, Any]) -> None:
        for name, k in KNOBS.items():
            self.k.ke_knob(k, float(o.get(name, 1)))
        self.k.ke_master(float(o.get("master", 1)))

    def bands(self) -> list[float]:
        self.k.ke_bands(self._bands)
        return list(self._bands)

    # ---- voces ----
    def tuner(self, voice: int) -> tuple[float, float]:
        """(nota MIDI con decimales o -1, volumen) de una voz abierta."""
        level = C.c_float()
        return float(self.k.ke_tuner(voice, C.byref(level))), level.value

    def read(self, voice: int) -> tuple[float | None, float]:
        m, lv = C.c_float(), C.c_float()
        self.k.ke_voice_read(voice, C.byref(m), C.byref(lv))
        return (m.value if m.value > 0 else None), lv.value

    def fx(self, gate: float, tune: str, scale: list[bool] | None) -> None:
        bits = sum(1 << i for i, on in enumerate(scale) if on) if scale else 0
        self.k.ke_fx(gate, TUNE.get(tune, 0), bits)

    # ---- avance y sonidos ----
    def preview(self, folder: Path, names: Sequence[str], t: float, seconds: float = 25) -> None:
        self.k.ke_preview(len(names), (C.c_char_p * len(names))(*(str(folder / f"{n}.flac").encode() for n in names)),
                          t, seconds)

    def sfx(self, name: str) -> None:
        """Sonidos cortos sintetizados, afinados entre sí. (frecuencia, duración, volumen, cuándo, forma, deslizar)"""
        now = time.perf_counter()
        if not self.sfx_on or now - self._last.get(name, 0) < (0.028 if name == "tick" else 0.045):
            return
        self._last[name] = now
        for step in SFX.get(name, ()):
            if step[0] == "n":
                _, dur, gain, freq, q, sweep = step
                self.k.ke_noise(dur, gain, freq, q, 0, sweep)
            else:
                freq, dur, gain, at, shape, slide = (*step, *(0, 0, 0)[: 6 - len(step)])
                if name == "gold":
                    freq += random.random() * 400
                self.k.ke_tone(freq, dur, shape, gain, at, slide, 0.004)

    def close(self) -> None:
        self.k.ke_shutdown()


S, T, Q = 0, 1, 2  # seno, triángulo, cuadrada
SFX: dict[str, tuple] = {
    "move": ((1318, .05, .06, 0, T),),
    "select": ((784, .08, .12, 0, T), (1175, .12, .1, .05, T)),
    "back": ((660, .1, .09, 0, T, .6),),
    "toggle": (("n", .03, .15, 3500, 2, 0), (1568, .04, .05)),
    "error": ((196, .16, .08, 0, Q), (185, .18, .06, .09, Q)),
    "tick": ((2093, .025, .035),),
    "open": (("n", .22, .05, 600, .8, 4),),
    "close": (("n", .18, .04, 2400, .8, .25),),
    "star": ((1568, .5, .12), (2349, .6, .06, .02)),
    "turn": ((784, .18, .12, 0, T), (1047, .3, .12, .12, T)),
    "count": ((880, .12, .12, 0, T),),
    "go": ((1319, .35, .14, 0, T), (1760, .35, .06, .01)),
    "perfect": tuple((f, .18, .05, i * .04) for i, f in enumerate((2093, 2637, 3136, 4186))),
    "great": ((1568, .14, .06), (2093, .16, .05, .05)),
    "gold": ((2637, .12, .035),),
    "fanfare": (*((f, .5 - i * .05, .11, i * .11, T) for i, f in enumerate((523, 659, 784, 1047))),
                (1568, .9, .08, .46, T)),
    "record": tuple((f, .3, .09, i * .07, T) for i, f in enumerate((784, 988, 1175, 1568, 1976))),
}
