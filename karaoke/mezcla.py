"""La mezcla que se está escuchando, en un archivo (MP3, WAV, FLAC...): para ensayar en el colectivo, tocar encima en la plaza o mandársela a
la banda. Respeta las perillas (sin batería, voz bajita...), el tono y la velocidad elegidos."""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from .config import ffmpeg_exe, last_words
from .daw import safe_name
from .sonido import NO_WINDOW

KNOB = {"vocals": "guide", "lead": "guide", "backing": "backing", "drums": "drums", "bass": "bass", "other": "other",
        "instrumental": "other"}


# extensión y cómo se guarda
FORMATS = {"mp3": ("mp3", ["-c:a", "libmp3lame", "-b:a", "256k", "-f", "mp3"]),
           "mp3_320": ("mp3", ["-c:a", "libmp3lame", "-b:a", "320k", "-f", "mp3"]),
           "wav": ("wav", ["-c:a", "pcm_s24le", "-f", "wav"]), "flac": ("flac", ["-c:a", "flac", "-f", "flac"]),
           "m4a": ("m4a", ["-c:a", "aac", "-b:a", "256k", "-f", "ipod"]),
           "ogg": ("ogg", ["-c:a", "libvorbis", "-q:a", "7", "-f", "ogg"])}


def which(stems: list[str]) -> list[str]:
    """Las pistas que suenan juntas (la voz entera sobra si están la principal y los coros). Puede faltar alguna: las que
    van en silencio no se pasan a otro tono."""
    have = set(stems)
    voice = ["vocals"] if "vocals" in have and not {"lead", "backing"} <= have else ["lead", "backing"]
    band = ["drums", "bass", "other"] if {"drums", "bass", "other"} & have else ["instrumental"]
    return [s for s in voice + band if s in have]


def audible(stems: list[str], mix: dict[str, Any]) -> dict[str, float]:
    """Las pistas que se escuchan con esas perillas y el volumen de cada una."""
    out = {s: max(0.0, min(1.5, float(mix.get(KNOB[s], 1)))) for s in which(stems)}
    out = {s: g for s, g in out.items() if g > 0.005}
    if not out:
        raise RuntimeError("Está todo en silencio: subí alguna perilla de la mezcla")
    return out


def label(mix: dict[str, float], key: int, tempo: float, cents: int = 0) -> str:
    """Lo que se cambió, para el nombre del archivo."""
    out = [f"sin {n}" for k, n in (("guide", "voz"), ("drums", "batería"), ("bass", "bajo"), ("other", "guitarras y teclados"))
           if mix.get(k, 1) < 0.02]
    if key:
        out.append(f"tono {key:+d}")
    if cents:
        out.append(f"afinación {cents:+d}")
    if tempo != 1:
        out.append(f"{round(tempo * 100)} %")
    return ", ".join(out)


def export(folder: Path, out_root: Path, artist: str, track: str, mix: dict[str, Any], key: int, tempo: float,
           fmt: str = "mp3", cents: int = 0) -> Path:
    """folder: donde están las pistas en ese tono y velocidad."""
    files = {p.stem: p for p in folder.glob("*.flac")}
    use = [(files[s], g) for s, g in audible(list(files), mix).items()]
    ext, codec = FORMATS[fmt]
    out_root.mkdir(parents=True, exist_ok=True)
    extra = label(mix, key, tempo, cents)
    title = f"{artist} - {track}" if artist else track
    out = out_root / (safe_name(title) + (f" ({extra})" if extra else "") + "." + ext)
    tmp = out.with_suffix(".tmp")
    chain = ";".join(f"[{i}:a]volume={g:.3f}[a{i}]" for i, (_, g) in enumerate(use))
    chain += ";" + "".join(f"[a{i}]" for i in range(len(use))) + f"amix=inputs={len(use)}:normalize=0,alimiter=limit=0.95:level=0[m]"
    cmd = [ffmpeg_exe(), "-y", "-v", "error"]
    for p, _ in use:
        cmd += ["-i", str(p)]
    cmd += ["-filter_complex", chain, "-map", "[m]", "-ar", "44100", *codec[:-2], "-metadata",
            f"title={track}{f' ({extra})' if extra else ''}", "-metadata", f"artist={artist}", *codec[-2:], str(tmp)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if r.returncode:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"No se pudo guardar la mezcla: {last_words(r.stderr)}")
    tmp.replace(out)
    return out
