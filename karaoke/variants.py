"""Cambio de tono y de velocidad de un tema (como la perilla de "key" de las máquinas de karaoke).

Se hace una vez por combinación con el filtro rubberband de ffmpeg sobre cada pista separada y queda guardado en
stems/v_k+2_t100/. La batería no tiene nota: si solo cambia el tono se usa la original (suena mejor y tarda menos).
Medido en un tema de 3:30: ~15 s por pista, las pistas en paralelo.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from .config import ffmpeg_exe

# sin ventana y con menos prioridad: se hace mientras suena otra velocidad y el sonido va primero
QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
KEEP = 3  # variantes guardadas por tema (cada una pesa lo mismo que las pistas originales)
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def normalize(key: int, tempo: float) -> tuple[int, float]:
    key = max(-6, min(6, int(round(key))))
    tempo = max(0.5, min(1.3, round(float(tempo) / 0.05) * 0.05))  # 50 %: para sacar un tema de a poco
    return key, round(tempo, 2)


def variant_name(key: int, tempo: float) -> str:
    return f"v_k{key:+d}_t{int(round(tempo * 100))}"


def make_variant(stems: Path, key: int, tempo: float,
                 progress: Callable[[float], None] | None = None) -> str:
    """Devuelve la carpeta (relativa a la canción) con las pistas en el tono y la velocidad pedidos."""
    key, tempo = normalize(key, tempo)
    if key == 0 and tempo == 1:
        return "stems"
    name = variant_name(key, tempo)
    out = stems / name
    with _locks_guard:
        lock = _locks.setdefault(str(out), threading.Lock())
    with lock:
        sources = sorted(p for p in stems.glob("*.flac"))
        if {"lead", "backing"} <= {p.stem for p in sources}:
            sources = [p for p in sources if p.stem != "vocals"]  # no suena si están la voz principal y los coros
        if not sources:
            raise RuntimeError("El tema todavía no tiene las pistas separadas")
        if out.exists() and all((out / p.name).exists() for p in sources):
            os.utime(out)
            return f"stems/{name}"
        tmp = stems / f"{name}.tmp"
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        done = [0]

        def one(src: Path) -> None:
            dst = tmp / src.name
            if src.stem == "drums" and tempo == 1:
                try:
                    os.link(src, dst)
                except OSError:
                    shutil.copy2(src, dst)
            else:
                pitch = 1.0 if src.stem == "drums" else 2 ** (key / 12)
                af = f"rubberband=pitch={pitch:.6f}:tempo={tempo:.4f}"
                if src.stem in ("vocals", "lead", "backing"):
                    af += ":formant=preserved"  # la voz guía no queda "de ardilla"
                cmd = [ffmpeg_exe(), "-y", "-v", "error", "-i", str(src), "-af", af, "-sample_fmt", "s16",
                       "-c:a", "flac", str(dst)]
                r = subprocess.run(cmd, capture_output=True, text=True, creationflags=QUIET)
                if r.returncode != 0 and "rubberband" in r.stderr.lower():
                    # ffmpeg sin rubberband (puede pasar en la Mac): tono por remuestreo, suena menos natural pero anda
                    cmd[cmd.index("-af") + 1] = simple_filter(pitch, tempo)
                    r = subprocess.run(cmd, capture_output=True, text=True, creationflags=QUIET)
                if r.returncode != 0:
                    raise RuntimeError(f"No se pudo cambiar el tono: {r.stderr.strip()[-300:]}")
            done[0] += 1
            if progress:
                progress(done[0] / len(sources))

        with ThreadPoolExecutor(max_workers=min(4, len(sources))) as ex:
            list(ex.map(one, sources))
        shutil.rmtree(out, ignore_errors=True)
        tmp.rename(out)
        prune(stems)
        return f"stems/{name}"


def simple_filter(pitch: float, tempo: float) -> str:
    """Lo mismo que rubberband con filtros que trae cualquier ffmpeg: se cambia la frecuencia (sube el tono y acelera)
    y atempo devuelve la velocidad pedida (cada atempo acepta de 0,5 a 2)."""
    rest, parts = tempo / pitch, []
    while rest > 2.0:
        parts.append("atempo=2.0")
        rest /= 2.0
    while rest < 0.5:
        parts.append("atempo=0.5")
        rest /= 0.5
    parts.append(f"atempo={rest:.6f}")
    return f"asetrate={44100 * pitch:.3f},aresample=44100," + ",".join(parts)


def prune(stems: Path, keep: int = KEEP) -> None:
    olds = sorted((p for p in stems.glob("v_k*") if p.is_dir() and not p.name.endswith(".tmp")),
                  key=lambda p: p.stat().st_mtime, reverse=True)
    for p in olds[keep:]:
        shutil.rmtree(p, ignore_errors=True)
