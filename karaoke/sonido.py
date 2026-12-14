"""Leer y escribir audio sin librerías pesadas."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from .config import ffmpeg_exe

SR = 44100
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def decode(src: Path, sr: int = SR, channels: int = 2) -> np.ndarray:
    """Cualquier archivo de audio o video -> (canales, muestras) float32."""
    r = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(src), "-vn", "-ac", str(channels), "-ar", str(sr),
                        "-f", "f32le", "-"], capture_output=True, creationflags=NO_WINDOW)
    x = np.frombuffer(r.stdout, np.float32)
    if len(x) < sr * channels // 2:
        raise RuntimeError("No se pudo leer el audio: " + r.stderr.decode("utf-8", "replace").strip()[-200:])
    return x[: len(x) // channels * channels].reshape(-1, channels).T.copy()


def to_i16(x: np.ndarray) -> np.ndarray:
    """(canales, muestras) float -> (muestras, canales) int16."""
    return (np.clip(x.T, -1.0, 1.0) * 32767.0).round().astype("<i2")


def write_flac(path: Path, pcm: np.ndarray, sr: int = SR) -> None:
    import soundfile as sf

    tmp = path.with_suffix(".tmp")
    sf.write(str(tmp), pcm, sr, format="FLAC", subtype="PCM_16", compression_level=0.3)
    tmp.replace(path)


def read(path: Path) -> np.ndarray:
    """(canales, muestras) float32 de un FLAC/WAV."""
    import soundfile as sf

    return sf.read(str(path), dtype="float32", always_2d=True)[0].T


def mono16k(x: np.ndarray, sr: int = SR) -> np.ndarray:
    """(canales, muestras) -> mono a 16 kHz, para los modelos que escuchan la voz."""
    import soxr

    return soxr.resample(x.mean(0), sr, 16000, quality="HQ").astype(np.float32)
