"""La mezcla que se está escuchando, en un MP3: para ensayar en el colectivo, tocar encima en la plaza o mandársela a
la banda. Respeta las perillas (sin batería, voz bajita...), el tono y la velocidad elegidos."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from .config import ffmpeg_exe
from .daw import safe_name
from .sonido import NO_WINDOW

KNOB = {"vocals": "guide", "lead": "guide", "backing": "backing", "drums": "drums", "bass": "bass", "other": "other",
        "instrumental": "other"}


def which(stems: list[str]) -> list[str]:
    """Las pistas que suenan juntas (la voz entera sobra si están la principal y los coros)."""
    voice = ["lead", "backing"] if {"lead", "backing"} <= set(stems) else ["vocals"]
    band = ["drums", "bass", "other"] if "drums" in stems else ["instrumental"]
    return [s for s in voice + band if s in stems]


def label(mix: dict[str, float], key: int, tempo: float) -> str:
    """Lo que se cambió, para el nombre del archivo."""
    out = [f"sin {n}" for k, n in (("guide", "voz"), ("drums", "batería"), ("bass", "bajo"), ("other", "guitarras y teclados"))
           if mix.get(k, 1) < 0.02]
    if key:
        out.append(f"tono {key:+d}")
    if tempo != 1:
        out.append(f"{round(tempo * 100)} %")
    return ", ".join(out)


def export(folder: Path, out_root: Path, artist: str, track: str, mix: dict[str, Any], key: int, tempo: float) -> Path:
    """folder: donde están las pistas en ese tono y velocidad."""
    files = {p.stem: p for p in folder.glob("*.flac")}
    use = [(files[s], max(0.0, min(1.5, float(mix.get(KNOB[s], 1))))) for s in which(list(files))]
    use = [(p, g) for p, g in use if g > 0.005]
    if not use:
        raise RuntimeError("Está todo en silencio: subí alguna perilla de la mezcla")
    out_root.mkdir(parents=True, exist_ok=True)
    extra = label(mix, key, tempo)
    title = f"{artist} - {track}" if artist else track
    out = out_root / (safe_name(title) + (f" ({extra})" if extra else "") + ".mp3")
    tmp = out.with_suffix(".tmp")
    chain = ";".join(f"[{i}:a]volume={g:.3f}[a{i}]" for i, (_, g) in enumerate(use))
    chain += ";" + "".join(f"[a{i}]" for i in range(len(use))) + f"amix=inputs={len(use)}:normalize=0,alimiter=limit=0.95:level=0[m]"
    cmd = [ffmpeg_exe(), "-y", "-v", "error"]
    for p, _ in use:
        cmd += ["-i", str(p)]
    cmd += ["-filter_complex", chain, "-map", "[m]", "-c:a", "libmp3lame", "-b:a", "256k", "-metadata",
            f"title={track}{f' ({extra})' if extra else ''}", "-metadata", f"artist={artist}", "-f", "mp3", str(tmp)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if r.returncode:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"No se pudo guardar el MP3: {r.stderr.strip()[-200:]}")
    tmp.replace(out)
    return out
