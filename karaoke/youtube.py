"""YouTube: reconocer links, buscar y bajar video (sin audio) + audio por separado con yt-dlp."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable


from .config import ffmpeg_exe

YT_ID = re.compile(r"(?:[?&]v=|/shorts/|youtu\.be/|/embed/|/live/|/v/)([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])")
NOT_VIDEO = re.compile(r"youtube\.com/(?:channel/|c/|user/|@|playlist\b)", re.I)
NOISE = re.compile(
    r"\s*[\(\[][^\)\]]*(official|oficial|video|lyric|letra|audio|visualizer|hd|4k|remaster|live|en vivo|"
    r"clip|mv|m/v|karaoke|explicit)[^\)\]]*[\)\]]",
    re.I,
)


# Lo que escribe una persona: palabras enteras (Babasonicos, RADIOACTIVE, LosPalmeras, Eminem-Stan).
WORD = re.compile(r"[a-z]+|[A-Z]+|[A-Z][a-z]+|(?:[A-Z][a-z]{2,}){2,}|[A-Z][a-z][A-Z][a-z]{3,}")
MAX_LIST = 300  # temas que se agregan de una vez (una lista de YouTube, un pegote de renglones, una carpeta)


def _typed(text: str) -> bool:
    """¿Esas 11 letras son una palabra para buscar, y no el código de un video? Los códigos mezclan mayúsculas, minúsculas
    y números sin orden. Al 1 % que igual parece una palabra se lo busca: pegando el link entero entra siempre."""
    words = re.findall(r"[A-Za-z]+", text)
    return (len(re.findall(r"[0-9]+", text)) <= 1 and max(map(len, words), default=0) >= 4
            and all(WORD.fullmatch(w) for w in words))


def youtube_id(text: str) -> str | None:
    text = text.strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", text) and not _typed(text):
        return text
    m = YT_ID.search(text)
    return m.group(1) if m else None


def is_url(text: str) -> bool:
    return text.strip().lower().startswith(("http://", "https://", "www.", "youtu", "m.youtube"))


def not_a_video(text: str) -> bool:
    """Links de canales o listas (sin un video puntual)."""
    return bool(NOT_VIDEO.search(text)) and not YT_ID.search(text)


def _channel_artist(uploader: str) -> str:
    return re.sub(r"\s*(- Topic|VEVO|Official|Oficial|Music|Records|TV)\s*$", "", uploader or "", flags=re.I).strip()


def _words(s: str) -> set[str]:
    from .lyrics import norm

    return {w for w in norm(s).split() if len(w) > 2}


def split_title(title: str, uploader: str = "") -> tuple[str, str]:
    """Separa artista y tema del título de YouTube.

    'Soda Stereo - De Música Ligera (Official Video)' -> ('Soda Stereo', 'De Música Ligera')
    'Flight 956 (Porco Rex) - Indio Solari y LFDAA' (canal Indio Solari) -> ('Indio Solari', 'Flight 956')
    """
    clean = NOISE.sub("", title)
    clean = re.sub(r"\s*\|.*$", "", clean)
    clean = re.sub(r"\s*\b(?:ft|feat|featuring)\b\.?\s.*?(?=\s[-–—~]\s|$)", "", clean, flags=re.I).strip(" -–—\"'")
    channel = _channel_artist(uploader)
    parts: list[str] = []
    for sep in (" - ", " – ", " — ", " ~ "):
        if sep in clean:
            parts = [p.strip(" \"'") for p in clean.split(sep) if p.strip(" \"'")]
            break
    if not parts:
        for sep in (" -", "- ", ": "):
            if sep in clean:
                parts = [p.strip(" \"'") for p in clean.split(sep, 1)]
                break
    if len(parts) >= 2:
        # El artista es la parte que se parece al canal ("Tema - Disco - Artista" en canales oficiales).
        cw = _words(channel)
        best = max(range(len(parts)), key=lambda i: len(cw & _words(parts[i])) if cw else 0)
        if cw and cw & _words(parts[best]) and best != 0:
            artist_part = parts[best]
            track = parts[0]
            artist = channel if len(cw & _words(artist_part)) >= len(cw) else artist_part
            artist = re.split(r"\s+(?:y|&|and|x)\s+", artist)[0].strip()
            return artist, _strip_parens(track)
        return parts[0], _strip_parens(parts[1])
    return channel, _strip_parens(clean.strip())


def _strip_parens(track: str) -> str:
    """'Flight 956 (Porco Rex)' -> 'Flight 956'; deja el texto si quedaría vacío."""
    t = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", track).strip()
    return t or track


def _base_opts() -> dict[str, Any]:
    return {
        "quiet": True,
        "noprogress": True,
        "no_warnings": True,
        "noplaylist": True,
        "ffmpeg_location": ffmpeg_exe(),
        "js_runtimes": {"node": {}, "deno": {}},
    }


def search(query: str, limit: int = 6) -> list[dict[str, Any]]:
    from yt_dlp import YoutubeDL

    with YoutubeDL({**_base_opts(), "extract_flat": True}) as ydl:
        info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    out = []
    for e in info.get("entries") or []:
        # solo videos (la búsqueda también devuelve canales y listas)
        if not e or not re.fullmatch(r"[A-Za-z0-9_-]{11}", str(e.get("id") or "")) or not e.get("duration"):
            continue
        thumbs = e.get("thumbnails") or []
        out.append({
            "youtube_id": e["id"],
            "url": f"https://www.youtube.com/watch?v={e['id']}",
            "title": e.get("title") or "",
            "channel": e.get("channel") or e.get("uploader") or "",
            "duration": e.get("duration") or 0,
            "thumbnail": thumbs[-1]["url"] if thumbs else f"https://i.ytimg.com/vi/{e['id']}/hqdefault.jpg",
        })
    return out


def is_playlist(text: str) -> bool:
    return bool(re.search(r"[?&]list=[A-Za-z0-9_-]+", text)) or "youtube.com/playlist" in text.lower()


def playlist(url: str, limit: int = MAX_LIST) -> dict[str, Any]:
    """Videos de una lista de YouTube (sin bajarlos): título, temas, cuántos tiene en total y si quedó cortada (cut)."""
    from yt_dlp import YoutubeDL

    m = re.search(r"[?&]list=([A-Za-z0-9_-]+)", url)
    if m:
        url = f"https://www.youtube.com/playlist?list={m.group(1)}"
    opts = {**_base_opts(), "extract_flat": True, "noplaylist": False, "playlistend": limit}
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    items = []
    for e in info.get("entries") or []:
        vid = str((e or {}).get("id") or "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
            continue
        items.append({
            "youtube_id": vid,
            "url": f"https://www.youtube.com/watch?v={vid}",
            "title": e.get("title") or "",
            "channel": e.get("channel") or e.get("uploader") or "",
            "duration": e.get("duration") or 0,
            "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        })
    # si no se llegó al tope se leyó entera, diga lo que diga YouTube (cuenta también los videos borrados o privados)
    count = int(info.get("playlist_count") or 0)
    cut = len(info.get("entries") or []) >= limit and count != limit
    return {"title": info.get("title") or "Lista", "items": items, "total": max(len(items), count) if cut else len(items),
            "cut": cut}


def fetch_info(url: str) -> dict[str, Any]:
    from yt_dlp import YoutubeDL

    with YoutubeDL(_base_opts()) as ydl:
        return ydl.sanitize_info(ydl.extract_info(url, download=False))


VIDEO_FMT = (
    "bv*[height<={h}][vcodec^=avc1]/bv*[height<={h}][vcodec~='^vp0?9']/bv*[height<={h}]/"
    "bv*/b[height<={h}]/b"
)


# El mismo audio (AAC 128k) en el formato por partes (234) no tiene la espera de 5 s que YouTube le pone al otro.
AUDIO_FMT = "234/ba[ext=m4a]/ba/b"


def describe(info: dict[str, Any], artist: str = "", track: str = "") -> dict[str, Any]:
    """Título, artista y tema a partir de lo que dice YouTube."""
    artist, track = artist or info.get("artist") or "", track or info.get("track") or ""
    if not (artist and track):
        a2, t2 = split_title(info.get("title") or "", info.get("channel") or info.get("uploader") or "")
        artist, track = artist or a2, track or t2
    return {
        "youtube_id": info.get("id"),
        "title": info.get("title") or "",
        "artist": artist.split(",")[0].strip(),
        "track": track,
        "duration": float(info.get("duration") or 0),
        "language": info.get("language") or "",
        "channel": info.get("channel") or info.get("uploader") or "",
    }


def _clean(dest: Path, stem: str) -> None:
    for p in dest.glob(f"{stem}.*"):
        p.unlink(missing_ok=True)


def _fetch(url: str, dest: Path, stem: str, fmt: str, on_info: Callable[[dict[str, Any]], None] | None = None,
           progress: Callable[[float], None] | None = None) -> Path:
    from yt_dlp import YoutubeDL

    dest.mkdir(parents=True, exist_ok=True)
    _clean(dest, stem)

    def seen(info: dict[str, Any], *, incomplete: bool = False):
        nonlocal on_info
        if on_info and info.get("title") and info.get("duration"):
            f, on_info = on_info, None
            f(info)
        return None  # no descarta nada: solo avisa apenas se conocen los datos, antes de bajar

    def hook(d: dict[str, Any]) -> None:
        if progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if d.get("fragment_count"):
                progress(min(1.0, (d.get("fragment_index") or 0) / d["fragment_count"]))
            elif total:
                progress(min(1.0, (d.get("downloaded_bytes") or 0) / total))

    with YoutubeDL({**_base_opts(), "format": fmt, "outtmpl": str(dest / f"{stem}.%(ext)s"), "match_filter": seen,
                    "progress_hooks": [hook], "concurrent_fragment_downloads": 6, "retries": 5, "fragment_retries": 12,
                    # un pedazo que se cuelga se vuelve a pedir enseguida (con 20 s de espera, uno solo costaba un minuto)
                    "socket_timeout": 5 if stem == "audio" else 15, "fixup": "never" if stem == "audio" else "detect_or_warn"}) as ydl:
        ydl.extract_info(url, download=True)
    out = next((p for p in sorted(dest.glob(f"{stem}.*")) if p.suffix not in (".part", ".ytdl")), None)
    if not out:
        raise RuntimeError(f"No se pudo bajar el {stem}")
    return out


def download_audio(url: str, dest: Path, on_info: Callable[[dict[str, Any]], None] | None = None,
                   progress: Callable[[float], None] | None = None) -> Path:
    return _fetch(url, dest, "audio", AUDIO_FMT, on_info, progress)


def download_video(url: str, dest: Path, max_height: int = 1080) -> Path:
    """El video se baja aparte (a una carpeta temporal) y aparece entero cuando terminó."""
    tmp = dest / "_video"
    tmp.mkdir(parents=True, exist_ok=True)
    f = _fetch(url, tmp, "video", VIDEO_FMT.format(h=max_height))
    out = dest / f.name
    f.replace(out)
    import shutil

    shutil.rmtree(tmp, ignore_errors=True)
    return out


def download_cover(vid: str, dest: Path) -> bool:
    import httpx  # recién acá: httpx tarda ~0,15 s en cargar y no hace falta para arrancar

    for name in ("maxresdefault", "sddefault", "hqdefault"):  # la más grande que haya: se ve en una tele
        try:
            r = httpx.get(f"https://i.ytimg.com/vi/{vid}/{name}.jpg", timeout=10, follow_redirects=True)
            if r.status_code == 200 and len(r.content) > 3000:
                (dest / "cover.jpg").write_bytes(r.content)
                return True
        except httpx.HTTPError:
            return False
    return False


def preload() -> None:
    """Deja yt-dlp ya leído del disco: el primer tema de la noche no espera por eso."""
    try:
        import yt_dlp  # noqa: F401
    except ImportError:
        pass
