"""Separación de pistas en la GPU, pensada para esperar lo menos posible.

1) Voz: BS-RoFormer sobre la mezcla, por ventanas de 8 s. Lo que ya es definitivo se va escribiendo en
   live/vocals.pcm y live/instrumental.pcm (44,1 kHz, 16 bits, estéreo), y la pantalla lo puede ir tocando.
2) Banda: HTDemucs parte el instrumental en batería / bajo / resto, de fondo.
3) Coros (opcional): MelBand RoFormer parte la voz en principal y coros, de fondo.

La calidad es la misma de siempre (mismos modelos, misma superposición): lo que cambia es el orden.
"""
from __future__ import annotations

import logging
import shutil
import time
from pathlib import Path
from typing import Callable

import numpy as np

from . import sonido
from .config import Settings
from .ia import pesos

log = logging.getLogger("karaoke.separate")
STEMS = ("vocals", "drums", "bass", "other")
SR = sonido.SR
Say = Callable[[float, str], None]


def variant_of(settings: Settings, name: str) -> str:
    """El modelo elegido en Ajustes para ese papel (voz, coros, banda; la letra tiene uno solo)."""
    return {"voz": settings.ai_voice, "coros": settings.ai_backing, "banda": settings.ai_band}.get(name, name)


def load(settings: Settings, name: str, say: Say | None = None):
    variant = variant_of(settings, name)
    label = pesos.MODELS[variant]["label"]
    return pesos.load(settings.models_dir, name, pesos.device(settings.device),
                      (lambda p: say(p * 0.02, f"Bajando el {label} (solo la primera vez): {p:.0%}")) if say else None,
                      variant)


def voice_stream(settings: Settings, mix: np.ndarray, live: Path,
                 on_audio: Callable[[np.ndarray, int, float], None] | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Separa la voz avisando a medida que avanza: on_audio(voz hasta ahora, muestras listas, veces tiempo real).
    Devuelve (voz, instrumental) en float (2, muestras)."""
    import torch
    import torch.nn.functional as F

    from .ia.roformer import CHUNK

    model = load(settings, "voz")
    dev = next(model.parameters()).device
    n = mix.shape[1]
    x = torch.from_numpy(mix).to(dev)
    if n < CHUNK:
        x = F.pad(x, (0, CHUNK - n))
    total, step = x.shape[1], CHUNK // settings.ai_passes
    starts = list(range(0, total - CHUNK + 1, step))
    if starts[-1] != total - CHUNK:
        starts.append(total - CHUNK)
    win = torch.hamming_window(CHUNK, periodic=False, device=dev)
    acc, cnt = torch.zeros_like(x), torch.zeros(total, device=dev)
    voice = np.zeros((2, n), np.float32)
    live.mkdir(parents=True, exist_ok=True)
    (live / "frames").write_text(str(n))  # cuánto va a durar: la pantalla reserva lugar de entrada
    done, i = 0, 0
    t0 = time.perf_counter()
    with open(live / "vocals.pcm", "wb", buffering=0) as fv, open(live / "instrumental.pcm", "wb", buffering=0) as fi:
        while i < len(starts):
            grp = starts[i:i + (1 if i < 10 else 2)]  # de a una al principio (arranca antes), después de a dos
            with torch.inference_mode():
                y = model(torch.stack([x[:, s:s + CHUNK] for s in grp]))
                for s, yy in zip(grp, y):
                    acc[:, s:s + CHUNK] += yy * win
                    cnt[s:s + CHUNK] += win
                i += len(grp)
                upto = min(n, starts[i] if i < len(starts) else n)  # lo que ya no va a cambiar
                if upto > done:
                    voice[:, done:upto] = (acc[:, done:upto] / cnt[done:upto].clamp(min=1e-10)).cpu().numpy()
            if upto > done:
                fv.write(sonido.to_i16(voice[:, done:upto]).tobytes())
                fi.write(sonido.to_i16(mix[:, done:upto] - voice[:, done:upto]).tobytes())
                done = upto
                if on_audio:
                    on_audio(voice, done, done / SR / max(1e-3, time.perf_counter() - t0))
    return voice, mix - voice


def save_voice(stems: Path, voice: np.ndarray, inst: np.ndarray) -> None:
    stems.mkdir(parents=True, exist_ok=True)
    sonido.write_flac(stems / "instrumental.flac", sonido.to_i16(inst))
    sonido.write_flac(stems / "vocals.flac", sonido.to_i16(voice))


def split_band(settings: Settings, stems: Path, say: Say | None = None) -> None:
    """instrumental.flac -> drums, bass, other."""
    from .ia import demucs

    inst = sonido.read(stems / "instrumental.flac")
    model = load(settings, "banda", say)
    model.voice = False  # la voz se descarta: la versión de 4 redes se ahorra una
    out = demucs.split(model, inst, shifts=settings.ai_passes, batch=4, progress=(lambda p: say(p, "Separando batería, bajo y resto")) if say else None)
    # La "voz" que Demucs encuentra en el instrumental son restos que se le escaparon al primer modelo: se descarta
    # para que el karaoke quede más limpio.
    for name in ("drums", "bass", "other"):
        sonido.write_flac(stems / f"{name}.flac", sonido.to_i16(out[name]))
    (stems / "instrumental.flac").unlink(missing_ok=True)


def split_fast(settings: Settings, mix: np.ndarray, stems: Path, say: Say | None = None) -> np.ndarray:
    """Modo rápido: solo HTDemucs sobre la mezcla (~8 s por tema, se escucha más voz residual). Devuelve la voz."""
    from .ia import demucs

    model = load(settings, "banda", say)
    model.voice = True
    out = demucs.split(model, mix, shifts=settings.ai_passes, batch=4, progress=(lambda p: say(p, "Separando pistas (rápido)")) if say else None)
    stems.mkdir(parents=True, exist_ok=True)
    for name in STEMS:
        sonido.write_flac(stems / f"{name}.flac", sonido.to_i16(out[name]))
    return out["vocals"]


def separate_backing(settings: Settings, stems: Path, say: Say | None = None) -> None:
    """Parte la voz en voz principal (lead.flac) y coros (backing.flac)."""
    from .ia import roformer

    voice = sonido.read(stems / "vocals.flac")
    model = load(settings, "coros", say)
    lead = roformer.extract(model, voice, overlap=settings.ai_passes, batch=2,
                            progress=(lambda p: say(p, "Separando coros de la voz principal")) if say else None)
    sonido.write_flac(stems / "lead.flac", sonido.to_i16(lead))
    sonido.write_flac(stems / "backing.flac", sonido.to_i16(voice - lead))


def clean_live(song_dir: Path) -> None:
    """Borra las pistas provisorias (si la pantalla las tiene abiertas, se borran en otra pasada)."""
    shutil.rmtree(song_dir / "live", ignore_errors=True)


def unload() -> None:
    pesos.unload()
