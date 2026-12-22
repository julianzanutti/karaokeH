"""Arma el instalador: salida/KaraokeH-Instalador.exe

  python instalador/armar.py               arma con la versión que dice karaoke/__init__.py
  python instalador/armar.py --librerias   además renueva las versiones de las librerías (requisitos.lock)

Hacen falta uv e Inno Setup 6. Lo que pesa (PyTorch, Qt, modelos) no va adentro: lo baja karaoke/preparar.py en cada PC.
El de la Mac y el de Linux se arman en GitHub (instalador/mac/armar_mac.sh, instalador/linux/armar_linux.sh). El de Linux
usa de acá `--candados <carpeta de trabajo> <carpeta de la app>`.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HERE = ROOT / "instalador"
OUT = HERE / "salida"
SRC = HERE / "armado"
PYTHON = "3.12"
ISCC = [os.environ.get("ISCC", ""), r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe")]


def run(*cmd: object, **kw) -> str:
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode:
        sys.exit(f"Falló: {' '.join(map(str, cmd))}\n{r.stdout[-3000:]}\n{r.stderr[-3000:]}")
    return r.stdout


def version() -> str:
    return re.search(r'__version__ = "([\d.]+)"', (ROOT / "karaoke/__init__.py").read_text("utf-8")).group(1)


def blocks(lock: str) -> dict[str, str]:
    """Un candado de uv, separado en {librería: su versión con las huellas}."""
    return {b.split("==")[0]: b.rstrip() for b in re.split(r"\n(?=\S)", lock.strip()) if "==" in b}


def split_locks(full: dict[str, str]) -> tuple[str, dict[str, str]]:
    """full: el candado entero de cada PyTorch {"cpu": ..., "cu128": ...}. Devuelve el de lo que va instalado en el paquete
    (todo menos PyTorch) y el de lo que agrega cada PyTorch: el mismo y, con CUDA, las librerías de NVIDIA."""
    base = blocks(full["cpu"])
    base.pop("torch")
    extra = {}
    for v, lock in full.items():
        mine = blocks(lock)
        bad = [n for n in base if n in mine and mine[n].split()[0] != base[n].split()[0]]
        if bad:
            sys.exit(f"Con PyTorch {v} cambian versiones que ya van en el paquete: {', '.join(bad)}")
        extra[v] = "\n".join(b for n, b in mine.items() if n not in base) + "\n"
    return "\n".join(base.values()) + "\n", extra


def linux_locks(work: Path, app: Path) -> None:
    """todo-cpu.lock, todo-cu128.lock... -> librerias.lock (lo instala el armado) y torch-*.lock (los usa preparar.py).
    requisitos.lock son todos los torch-*.lock juntos: si cambia, hay que preparar de nuevo."""
    base, extra = split_locks({p.stem.removeprefix("todo-"): p.read_text("utf-8")
                               for p in sorted(work.glob("todo-*.lock"))})
    (work / "librerias.lock").write_text(base, "utf-8", newline="\n")
    for v, lock in extra.items():
        (app / f"torch-{v}.lock").write_text(lock, "utf-8", newline="\n")
    (app / "requisitos.lock").write_text("".join(extra.values()), "utf-8", newline="\n")


def main() -> None:
    if sys.argv[1:2] == ["--candados"]:
        return linux_locks(Path(sys.argv[2]), Path(sys.argv[3]))
    uv = shutil.which("uv") or sys.exit("Falta uv: https://docs.astral.sh/uv/")
    iscc = next((p for p in ISCC if p and Path(p).exists()), None) or sys.exit("Falta Inno Setup 6: https://jrsoftware.org")
    lock = HERE / "requisitos.lock"
    if "--librerias" in sys.argv:
        run(uv, "pip", "compile", HERE / "requisitos.in", "--python-version", PYTHON, "--python-platform", "windows",
            "--generate-hashes", "--no-annotate", "--no-header", "--upgrade", "-o", lock)

    shutil.rmtree(SRC, ignore_errors=True)
    SRC.mkdir(parents=True)
    OUT.mkdir(exist_ok=True)
    skip = shutil.ignore_patterns("__pycache__", "*.pyc")
    for d in ("karaoke", "web"):
        shutil.copytree(ROOT / d, SRC / d, ignore=skip)
    for f in ("KaraokeH.exe", "LICENSE"):
        shutil.copy2(ROOT / f, SRC / f)
    shutil.copy2(uv, SRC / "uv.exe")
    # torch va aparte: cada PC baja el de su placa (ver preparar.py)
    libs = re.split(r"\n(?=\S)", lock.read_text("utf-8"))
    (SRC / "requisitos.lock").write_text("\n".join(b for b in libs if not b.startswith("torch==")), "utf-8", newline="\n")
    (SRC / "instalado").write_text("Los temas y los modelos van a %LOCALAPPDATA%\\KaraokeH\n", "utf-8")

    cache = HERE / "python"  # Python completo y portátil: no toca el que tenga la PC
    if not list(cache.glob(f"cpython-{PYTHON}.*/python.exe")):
        run(uv, "python", "install", PYTHON, "--install-dir", cache, "--no-bin", "--no-registry")
    py = max((p.parent for p in cache.glob(f"cpython-{PYTHON}.*/python.exe")), key=lambda p: [int(x) for x in re.findall(r"\d+", p.name)[:3]])
    shutil.copytree(py, SRC / "runtime", ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "test", "idlelib", "include", "libs"))

    v = version()
    print(f"KaraokeH {v} con Python {py.name}")
    run(iscc, "/Qp", f"/DVersion={v}", f"/DSrc={SRC}", f"/DOut={OUT}", HERE / "KaraokeH.iss")
    out = OUT / "KaraokeH-Instalador.exe"
    print(f"Listo: {out} ({out.stat().st_size / 2**20:.0f} MB)")


if __name__ == "__main__":
    main()
