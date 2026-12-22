"""Temas propios (un mp3, un video del celular, un wav...): se preparan igual que los de YouTube.

El archivo subido queda como source.<ext>; acá se saca el audio (audio.m4a), la portada y los datos (título y artista
de las etiquetas o del nombre), y aparte el video sin sonido (video.mp4/webm), que puede tardar mucho más que todo lo
demás: el de un iPhone hay que pasarlo entero a otro formato.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any, Callable

from .config import ffmpeg_exe
from .variants import QUIET
from .youtube import split_title

AUDIO_EXT = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg", ".opus", ".wma", ".aiff", ".aif", ".alac"}
VIDEO_EXT = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".wmv", ".mpg", ".mpeg", ".3gp"}
ALLOWED = AUDIO_EXT | VIDEO_EXT
BROWSER_VIDEO = {"h264", "vp8", "vp9", "av1"}


def probe(path: Path) -> dict[str, Any]:
    """Lo que dice ffmpeg del archivo: duración, si tiene video (y qué códec), etiquetas."""
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=QUIET)
    err = r.stderr
    out: dict[str, Any] = {"duration": 0.0, "video": None, "cover": False, "audio": False, "tags": {}}
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    if m:
        out["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    for line in err.splitlines():
        if "Stream #" in line and "Video:" in line:
            codec = line.split("Video:")[1].strip().split()[0].strip(",").lower()
            if "attached pic" in line:
                out["cover"] = True
            elif out["video"] is None:
                out["video"] = codec
        elif "Stream #" in line and "Audio:" in line:
            out["audio"] = True
        else:
            t = re.match(r"\s{4}(title|artist|album_artist)\s*:\s*(.+)$", line, re.I)
            if t and t.group(1).lower() not in out["tags"]:
                out["tags"][t.group(1).lower()] = t.group(2).strip()
    return out


def _run(args: list[str]) -> bool:
    r = subprocess.run([ffmpeg_exe(), "-y", "-v", "error", *args], capture_output=True, creationflags=QUIET)
    return r.returncode == 0


def import_video(src: Path, dest: Path, wanted: Callable[[], bool] = lambda: True) -> Path | None:
    """El video del archivo, sin sonido. Aparece entero cuando terminó (mientras tanto es video.tmp). wanted: si deja de
    dar True (borraron el tema) se corta."""
    codec = probe(src)["video"]
    if not codec:
        return None
    ext = "webm" if codec in ("vp8", "vp9") else "mp4"
    # otros códecs (HEVC del iPhone, etc.): se pasa a H.264 liviano para que la tele lo muestre
    how = ["-c:v", "copy"] if codec in BROWSER_VIDEO else ["-vf", "scale=-2:'min(720,ih)'", "-c:v", "libx264", "-preset",
                                                           "veryfast", "-crf", "26"]
    tmp, out = dest / "video.tmp", dest / f"video.{ext}"
    p = subprocess.Popen([ffmpeg_exe(), "-y", "-v", "error", "-nostdin", "-i", str(src), "-an", "-map", "0:v:0", *how,
                          "-f", ext, str(tmp)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=QUIET)
    while p.poll() is None:
        try:
            p.wait(1)
        except subprocess.TimeoutExpired:
            if not wanted():
                p.kill()
    if p.returncode:
        tmp.unlink(missing_ok=True)
        return None
    tmp.replace(out)
    return out


def import_file(src: Path, dest: Path, original_name: str = "", title: str = "", artist: str = "",
                video: bool = True) -> dict[str, Any]:
    """video=False: no se espera al video; "wants_video" dice si hay uno para sacar después con import_video."""
    info = probe(src)
    if not info["audio"]:
        raise RuntimeError("El archivo no tiene sonido (o ffmpeg no lo puede leer)")
    if not _run(["-i", str(src), "-vn", "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(dest / "audio.m4a")]):
        raise RuntimeError("No se pudo leer el audio del archivo")
    clip = import_video(src, dest) if video else None
    cover = dest / "cover.jpg"
    if info["cover"]:
        _run(["-i", str(src), "-an", "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=480:-2", str(cover)])
    elif info["video"]:
        at = max(0.0, info["duration"] * 0.25)
        _run(["-ss", f"{at:.1f}", "-i", str(src), "-an", "-frames:v", "1", "-vf", "scale=480:-2", str(cover)])

    stem = Path(original_name or src.name).stem
    stem = re.sub(r"^\d{1,3}[\s._-]+", "", stem).replace("_", " ").strip()  # "03 - Tema" -> "Tema"
    tag_artist = info["tags"].get("artist") or info["tags"].get("album_artist") or ""
    tag_title = info["tags"].get("title") or ""
    a2, t2 = split_title(stem)
    final_artist = artist or tag_artist or a2
    final_track = title or tag_title or t2 or stem
    return {
        "youtube_id": None,
        "title": f"{final_artist} - {final_track}" if final_artist else final_track,
        "artist": final_artist,
        "track": final_track,
        "duration": info["duration"],
        "language": "",
        "channel": "",
        # solo los nombres: esto queda en meta.json, que los celulares pueden pedir, y la ruta lleva el nombre del usuario
        "video": clip.name if clip else "",
        "audio": "audio.m4a",
        "has_cover": cover.exists(),
        "wants_video": bool(info["video"]) and not video,
    }
