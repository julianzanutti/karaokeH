"""Actualizaciones de la versión instalada.

La app: la pantalla mira si hay una versión nueva en GitHub y, si la aceptan, baja el instalador y lo corre encima.
yt-dlp (lo que baja de YouTube, que cambia seguido): se renueva solo, en una carpeta aparte, y se usa al abrir de nuevo.
"""
from __future__ import annotations

import hashlib
import logging
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

from . import REPO, __version__
from .config import ROOT, home

log = logging.getLogger("karaoke.actualizar")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
API = "https://api.github.com/repos/{}/releases/latest"
# lo que se baja para actualizar: el instalador en Windows, el disco con la app en la Mac, el paquete en Linux
KIND = {"darwin": ".dmg", "linux": ".tar.gz"}.get(sys.platform, ".exe")
UV = ROOT / ("uv.exe" if sys.platform == "win32" else "uv")


def installed() -> bool:
    return (ROOT / "instalado").exists()


def number(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4])


# ---------------------------------------------------------------- la app
def latest() -> dict[str, Any] | None:
    """La versión publicada, si es más nueva que esta: {version, notes, url, size, sha256}."""
    import httpx

    if not REPO or not installed():
        return None
    r = httpx.get(API.format(REPO), timeout=15, follow_redirects=True, headers={"Accept": "application/vnd.github+json"})
    if r.status_code == 404:  # todavía no hay ninguna publicada
        return None
    r.raise_for_status()
    d = r.json()
    version = str(d.get("tag_name") or "").lstrip("v")
    asset = next((a for a in d.get("assets") or [] if str(a.get("name", "")).lower().endswith(KIND)), None)
    if not asset or number(version) <= number(__version__):
        return None
    digest = str(asset.get("digest") or "")
    return {"version": ".".join(map(str, number(version))), "notes": str(d.get("body") or "").strip(),
            "url": asset["browser_download_url"], "size": int(asset["size"]),
            "sha256": digest.removeprefix("sha256:") if digest.startswith("sha256:") else ""}


def download(new: dict[str, Any], say: Callable[[float], None]) -> Path:
    """Baja el instalador y comprueba que sea exactamente el publicado."""
    import httpx

    if not new["sha256"]:
        raise RuntimeError("La versión publicada no trae su huella")
    folder = home() / "actualizacion"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    tmp, h, got = folder / "bajando.part", hashlib.sha256(), 0
    with httpx.stream("GET", new["url"], follow_redirects=True, timeout=60) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes(1 << 18):
                f.write(chunk)
                h.update(chunk)
                got += len(chunk)
                say(min(1.0, got / max(1, new["size"])))
    if h.hexdigest() != new["sha256"].lower():
        tmp.unlink()
        raise RuntimeError("La descarga llegó dañada")
    out = folder / f"KaraokeH-{new['version']}{KIND}"
    tmp.replace(out)
    return out


def unpack(setup: Path) -> Path:
    """Lo que hay que correr para instalar. En Linux está adentro del paquete: se abre mientras la app sigue en pantalla."""
    if sys.platform != "linux":
        return setup
    r = subprocess.run(["tar", "-xzf", str(setup), "-C", str(setup.parent)], capture_output=True, text=True)
    script = setup.parent / "KaraokeH/instalar.sh"
    if r.returncode or not script.exists():
        raise RuntimeError(f"No se pudo abrir el paquete: {r.stderr.strip()[-300:]}")
    setup.unlink()
    return script


def launch(setup: Path) -> None:
    """Corre el instalador encima de esta versión: espera a que la app se cierre, copia lo nuevo y la vuelve a abrir.
    En la Mac abre el disco con la versión nueva: se arrastra a Aplicaciones (reemplaza la anterior)."""
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(setup)])
        return
    if sys.platform == "linux":  # en otra sesión, para que siga cuando esta se cierre; lo que diga queda anotado
        with open(home() / "actualizar.log", "wb") as f:
            subprocess.Popen(["bash", str(setup), "--actualizar"], cwd=str(home()), start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=f, stderr=f)
        return
    subprocess.Popen([str(setup), "/SILENT", "/NORESTART", f"/DIR={ROOT}"], cwd=str(setup.parent), close_fds=True)


# ---------------------------------------------------------------- yt-dlp
def _base() -> Path:
    return home() / "ytdlp"


def _bundled() -> str:
    """El yt-dlp que vino con la app."""
    from importlib.metadata import distributions

    site = next((ROOT / "runtime/lib").glob("python3*/site-packages"), ROOT / "runtime/Lib/site-packages")
    return next((d.version for d in distributions(name="yt-dlp", path=[str(site)])), "0")


def ytdlp_path() -> Path | None:
    """La carpeta con el yt-dlp renovado, si es más nuevo que el que vino con la app."""
    if not installed():
        return None
    try:
        name = (_base() / "actual.txt").read_text("utf-8").strip()
    except OSError:
        return None
    d = _base() / name
    return d if re.fullmatch(r"[\d.]+", name) and (d / "yt_dlp").is_dir() and number(name) > number(_bundled()) else None


def renew_ytdlp() -> str:
    """Baja el yt-dlp más nuevo, lo prueba y lo deja para la próxima vez que se abra. Devuelve la versión o ''."""
    import httpx

    base = _base()
    stamp = base / "mirado.txt"
    if not installed() or (stamp.exists() and time.time() - stamp.stat().st_mtime < 20 * 3600):
        return ""
    r = httpx.get("https://pypi.org/pypi/yt-dlp/json", timeout=20, follow_redirects=True)
    r.raise_for_status()
    v = str(r.json()["info"]["version"])
    base.mkdir(parents=True, exist_ok=True)
    now = ytdlp_path()
    if not re.fullmatch(r"[\d.]+", v) or number(v) <= number(now.name if now else _bundled()):
        stamp.touch()
        return ""
    from .preparar import PY, env

    tmp = base / "nuevo"
    shutil.rmtree(tmp, ignore_errors=True)
    e = {**env(), "UV_CACHE_DIR": str(base / "descargas")}
    p = subprocess.run([str(UV), "pip", "install", "--python", str(PY), "--target", str(tmp),
                        f"yt-dlp[default]=={v}"], env=e, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=NO_WINDOW)
    shutil.rmtree(base / "descargas", ignore_errors=True)
    if p.returncode:
        raise RuntimeError(p.stderr[-800:])
    for x in tmp.iterdir():  # lo demás ya lo trae la app: mezclar versiones podría romper el servidor
        if not x.name.startswith("yt_dlp"):
            shutil.rmtree(x) if x.is_dir() else x.unlink()
    t = subprocess.run([str(PY), "-c", "import yt_dlp, yt_dlp_ejs; print(yt_dlp.version.__version__)"],
                       env={**e, "PYTHONPATH": str(tmp)}, capture_output=True, text=True, creationflags=NO_WINDOW)
    if t.returncode or number(t.stdout) != number(v):
        shutil.rmtree(tmp, ignore_errors=True)
        raise RuntimeError(f"yt-dlp {v} no pasó la prueba: {t.stderr[-500:]}")
    dst = base / v
    shutil.rmtree(dst, ignore_errors=True)
    tmp.replace(dst)
    (base / "actual.tmp").write_text(v, "utf-8")
    (base / "actual.tmp").replace(base / "actual.txt")
    stamp.touch()
    for old in base.iterdir():  # la que se está usando ahora no se toca
        if old.is_dir() and old != dst and old != now:
            shutil.rmtree(old, ignore_errors=True)
    log.info("yt-dlp %s listo para la próxima vez", v)
    return v
