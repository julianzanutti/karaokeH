"""Las pistas de un tema en otro tono y velocidad, para guardar una mezcla en un archivo.

Lo que se escucha en la app lo cambia el motor de audio en el momento; esto queda para exportar. Se hace con el filtro
rubberband de ffmpeg sobre cada pista que suena en esa mezcla, en una carpeta de paso que borra quien la pidió. La
batería no tiene nota: si solo cambia el tono se usa la original (suena mejor y tarda menos).
Medido en un tema de 3:30: ~15 s por pista, las pistas en paralelo.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Iterable

from .config import ffmpeg_exe, last_words

# sin ventana y con menos prioridad: se hace mientras suena un tema y el sonido va primero
QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


def normalize(key: float, tempo: float) -> tuple[int, float]:
    key = max(-6, min(6, int(round(key))))
    return key, round(max(0.5, min(1.3, float(tempo))), 2)  # 50 %: para sacar un tema de a poco


def variant_name(key: int, tempo: float) -> str:
    return f"v_k{key:+d}_t{int(round(tempo * 100))}"


def make_variant(stems: Path, key: int, tempo: float, progress: Callable[[float], None] | None = None,
                 cents: int = 0, only: Iterable[str] | None = None) -> str:
    """Devuelve la carpeta (relativa a la canción) con las pistas en el tono, la afinación fina y la velocidad pedidos.
    only: los nombres de las que hacen falta. Si no hay nada que cambiar devuelve "stems"; si no, es una carpeta de paso
    y la borra quien llama."""
    key, tempo = normalize(key, tempo)
    cents = max(-50, min(50, int(cents)))
    if key == 0 and tempo == 1 and cents == 0:
        return "stems"
    sources = sorted(stems.glob("*.flac"))
    if only is not None:
        only = set(only)
        sources = [p for p in sources if p.stem in only]
    elif {"lead", "backing"} <= {p.stem for p in sources}:
        sources = [p for p in sources if p.stem != "vocals"]  # no suena si están la voz principal y los coros
    if not sources:
        raise RuntimeError("El tema todavía no tiene las pistas separadas")
    out = stems / f"{variant_name(key, tempo)}.{uuid.uuid4().hex[:8]}"  # única: pueden guardar dos mezclas a la vez
    out.mkdir(parents=True)
    done = [0]

    def one(src: Path) -> None:
        dst = out / src.name
        if src.stem == "drums" and tempo == 1:
            try:
                os.link(src, dst)
            except OSError:
                shutil.copy2(src, dst)
        else:
            pitch = 1.0 if src.stem == "drums" else 2 ** ((key + cents / 100) / 12)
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
                raise RuntimeError(f"No se pudo cambiar el tono: {last_words(r.stderr, 300)}")
        done[0] += 1
        if progress:
            progress(done[0] / len(sources))

    try:
        with ThreadPoolExecutor(max_workers=min(4, len(sources))) as ex:
            list(ex.map(one, sources))
    except BaseException:
        shutil.rmtree(out, ignore_errors=True)
        raise
    return f"stems/{out.name}"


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


def drop(stems: Path) -> int:
    """Borra las pistas en otro tono o velocidad que se guardaban hasta la 3.7 (o que dejó una exportación cortada):
    cada juego pesa lo mismo que el tema. Devuelve cuántas carpetas eran."""
    olds = [p for p in stems.glob("v_k*") if p.is_dir()]
    for p in olds:
        shutil.rmtree(p, ignore_errors=True)
    return len(olds)
