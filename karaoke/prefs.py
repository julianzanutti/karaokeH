"""Ajustes que se cambian desde la pantalla (Ajustes): se guardan en <data_dir>/settings.json.

Los de rendimiento se aplican en vivo al procesamiento; los de pantalla, sonido y juego los usa la tele.
Los micrófonos, la salida de sonido y los jugadores de cada modo los recuerda la pantalla en pantalla.json.
"""
from __future__ import annotations

import json
import math
import os
import sys
import threading
from pathlib import Path
from typing import Any

from .config import ROOT, Settings

DEFAULTS: dict[str, Any] = {
    # pantalla
    "lyrics_size": 1.0,
    "lyrics_position": "bottom",
    "lyrics_fx": "wipe",
    "lyrics_font": "display",
    "highlight": "player",
    "video_dim": 0.45,
    "show_video": True,
    "show_pitch": True,
    "show_score": True,
    "show_next_line": True,
    "countdown": True,
    "show_keys": True,
    "next_notice": True,  # cerca del final del tema, avisar quién canta después
    # interfaz
    "ui_sounds": True,
    "ui_volume": 0.5,
    "previews": True,
    "preview_volume": 0.5,
    "animations": "full",
    "fullscreen": True,
    "pad_icons": "auto",
    "pad_rumble": True,
    "bg_animated": True,
    # sonido y micrófono
    "guide_default": 0.15,
    "mic_enabled": True,
    "monitor": True,
    "monitor_volume": 0.8,
    "reverb": 0.3,
    "tv_delay": 0.0,
    "mic_delay": 0.0,
    "phone_delay": 0.04,
    "phone_audio": True,
    "anti_feedback": True,
    "noise_gate": 0.35,
    "autotune": "off",
    "record": True,  # tener grabado lo que se acaba de cantar o tocar (se guarda en un archivo solo si lo piden)
    # juego
    "scoring": True,
    "difficulty": "normal",
    "line_ratings": True,
    "golden_notes": True,
    "results_screen": True,
    # músicos
    "instrument": "voz",
    "chord_names": "american",
    "chords_online": True,
    "chords_in_karaoke": False,
    "count_in": True,
    "loop_count_in": True,  # cuenta de un compás antes de cada vuelta de la parte que se repite
    "daw_auto": False,  # guardar las pistas separadas de cada tema nuevo para abrirlas en un DAW
    "daw_midi": False,  # sumarles los MIDI
    "daw_sampler": False,  # y una carpeta con loops, golpes y notas para un sampler
    "count_bars": "1",  # de cuántos compases es la cuenta
    "metronome_sound": "click",
    "metronome_eighths": False,  # golpes suaves en las corcheas
    "metronome_volume": 0.7,
    "lefty": False,
    "tuner_a4": 440,  # Hz del La del afinador
    "sheet_size": 1.0,  # letra y acordes del ensayo
    "note_lane": True,  # las notas del bajo y los golpes de batería, a medida que vienen
    # rendimiento
    "separation": "alta",
    "backing_vocals": False,
    "max_height": 1080,
    "whisper_model": "large-v3",
    "lite_mode": False,
    "unload_idle": True,
    "process_while_singing": True,
    # archivos que guarda el usuario
    "out_dir": "",  # vacío = Música
    "mix_format": "mp3",
    # avanzado: qué modelo de IA hace cada cosa
    "ai_voice": "voz",
    "ai_backing": "coros",
    "ai_band": "banda",
    "ai_passes": "2",
    "ai_device": "auto",
    "ai_reserve": "auto",
}

CHOICES: dict[str, set] = {
    "lyrics_position": {"bottom", "center"},
    "lyrics_fx": {"wipe", "bounce", "glow"},
    "lyrics_font": {"display", "classic", "rounded", "serif"},
    "animations": {"full", "reduced"},
    "pad_icons": {"auto", "ps", "xbox", "switch"},
    "difficulty": {"facil", "normal", "dificil", "experto"},
    "autotune": {"off", "soft", "hard"},
    "separation": {"alta", "rapida"},
    "max_height": {480, 720, 1080},
    "whisper_model": {"large-v3", "large-v3-turbo", "medium", "small"},
    "mix_format": {"mp3", "mp3_320", "wav", "flac", "m4a", "ogg"},
    "ai_voice": {"voz", "voz_limpia", "voz_llena", "voz_agil"},
    "ai_backing": {"coros", "coros_gabox"},
    "ai_band": {"banda", "banda_ft"},
    "ai_passes": {"2", "4"},
    "ai_device": {"auto", "cpu"},
    "ai_reserve": {"auto", "1", "2", "4", "6"},
    "instrument": {"voz", "guitarra", "piano", "bajo", "bateria"},
    "chord_names": {"american", "latin"},
    "count_bars": {"1", "2"},
    "metronome_sound": {"click", "madera", "campana"},
}
RANGES: dict[str, tuple[float, float]] = {
    "lyrics_size": (0.6, 1.8),
    "video_dim": (0.0, 0.95),
    "guide_default": (0.0, 1.0),
    "monitor_volume": (0.0, 1.5),
    "reverb": (0.0, 1.0),
    "ui_volume": (0.0, 1.0),
    "preview_volume": (0.0, 1.0),
    "mic_delay": (0.0, 0.5),
    "phone_delay": (0.0, 0.6),
    "tv_delay": (0.0, 0.5),
    "noise_gate": (0.0, 1.0),
    "metronome_volume": (0.0, 1.0),
    "tuner_a4": (430, 446),
    "sheet_size": (0.7, 1.6),
}
APPLIED_TO_SETTINGS = ("separation", "max_height", "whisper_model", "ai_voice", "ai_backing", "ai_band")


def mac_defaults() -> dict[str, Any]:
    """La primera vez en una Mac: Whisper corre en el procesador (no hay versión para la placa de Apple), así que va el
    rápido; con poca memoria (8 GB) la separación también va la rápida."""
    out: dict[str, Any] = {"whisper_model": "large-v3-turbo"}
    try:
        ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (ValueError, OSError, AttributeError):
        ram = 8
    if ram < 15:
        out["separation"] = "rapida"
    return out


def pc_defaults(pc: dict[str, Any]) -> dict[str, Any]:
    """Una PC sin placa (o con una chica) arranca con ajustes que se banca. pc: lo que dejó anotado el instalador."""
    small = {"separation": "rapida", "whisper_model": "large-v3-turbo"}
    if pc.get("variant") == "cpu":
        return {**small, "lite_mode": True}
    return small if float(pc.get("vram") or 0) < 5 else {}


def machine_defaults() -> dict[str, Any]:
    """Lo que cambia de los valores de fábrica en esta máquina."""
    if sys.platform == "darwin":
        return mac_defaults()
    try:
        where = ROOT / ("ia" if sys.platform == "linux" else "runtime")  # donde lo deja karaoke/preparar.py
        return pc_defaults(json.loads((where / "pc.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError, AttributeError):  # no se instaló con el instalador
        return {}


class Prefs:
    def __init__(self, settings: Settings):
        self.s = settings
        self.path: Path = settings.data_dir / "settings.json"
        self._lock = threading.Lock()
        self.values: dict[str, Any] = dict(DEFAULTS)
        self._device = (settings.device, "auto")  # el de config.json y lo último aplicado
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                self.values.update(self._clean(saved, strict=False))
            except (OSError, ValueError):
                pass
        else:
            self.values.update(machine_defaults())
        self._apply()

    def __getitem__(self, key: str) -> Any:
        return self.values[key]

    def _clean(self, data: dict[str, Any], strict: bool = True) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in data.items():
            if k not in DEFAULTS:
                if strict:
                    raise ValueError(f"Ajuste desconocido: {k}")
                continue
            d = DEFAULTS[k]
            try:
                if isinstance(d, bool):
                    if not isinstance(v, bool):
                        raise ValueError
                elif isinstance(d, (int, float)):
                    v = float(v)
                    if math.isnan(v):
                        raise ValueError
                    if isinstance(d, int):
                        v = round(v)
                elif isinstance(d, str):
                    v = str(v)
            except (TypeError, ValueError, OverflowError):
                if strict:
                    raise ValueError(f"Valor inválido para {k}: {v!r}") from None
                continue
            if k in CHOICES and v not in CHOICES[k]:
                if strict:
                    raise ValueError(f"Valor inválido para {k}: {v!r}")
                continue
            if k in RANGES:
                lo, hi = RANGES[k]
                v = max(lo, min(hi, v))
            if k == "out_dir" and strict and v and not (Path(v).is_absolute() and Path(v).is_dir()):
                raise ValueError("Esa carpeta no existe")
            if k == "highlight" and v != "player" and not (v.startswith("#") and len(v) in (4, 7)):
                if strict:
                    raise ValueError("El color tiene que ser 'player' o #rrggbb")
                continue
            out[k] = v
        return out

    def update(self, data: dict[str, Any]) -> dict[str, Any]:
        clean = self._clean(data)
        with self._lock:
            self.values.update(clean)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.values, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        self._apply()
        return self.values

    def reset(self) -> dict[str, Any]:
        """Como vino: con los ajustes que el instalador eligió para esta máquina, no los de una con buena placa."""
        return self.update({**DEFAULTS, **machine_defaults()})

    def _apply(self) -> None:
        for k in APPLIED_TO_SETTINGS:
            setattr(self.s, k, self.values[k])
        self.s.ai_passes = int(self.values["ai_passes"])
        want = self.values["ai_device"]
        if want != self._device[1]:  # solo si cambió: en la Mac puede haber pasado sola al procesador
            self._device = (self._device[0], want)
            self.s.device = "cpu" if want == "cpu" else self._device[0]
