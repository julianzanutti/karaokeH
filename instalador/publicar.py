"""Publica una versión: controla que no se escape nada privado, arma el instalador, sube el código y crea la versión en
GitHub. A los que ya tienen KaraokeH les aparece el botón Actualizar. Lo de Mac y Linux lo arma GitHub solo, al rato
(.github/workflows), y recién ahí les aparece a ellos.

  python instalador/publicar.py 3.1.1 "Qué cambió"

Hace falta git y gh con la sesión iniciada (gh auth login). La sesión queda en el llavero de Windows, nunca en esta carpeta.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INIT = ROOT / "karaoke/__init__.py"
KEYS = re.compile(
    rb"sk-[A-Za-z0-9_-]{20,}|AIza[0-9A-Za-z_-]{30,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{20,}|hf_[A-Za-z0-9]{30,}"
    rb"|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY"
    rb"|(?i:api[_-]?key|secret|token|passw(?:or)?d)\s*[=:]\s*[\"'][^\"'\s]{12,}[\"']")
PERSONAL = re.compile(rb"[A-Za-z]:[\\/]+Users[\\/]+[A-Za-z0-9]|[\w.+-]+@(?:gmail|hotmail|outlook|yahoo|live)\.\w+")
BAD_FILES = re.compile(r"(^|/)(library|models|tls|prueba|\.venv|backup-[^/]*)/|\.(env|pem|key|db|sqlite|log|mp3|mp4|wav|flac)$"
                       r"|(^|/)(\.env[^/]*|config\.json|settings\.json|pantalla\.json|local\.bat)$", re.I)


def run(*cmd: object, show: bool = False) -> str:
    r = subprocess.run([str(c) for c in cmd], cwd=ROOT, text=True, encoding="utf-8", errors="replace",
                       capture_output=not show)
    if r.returncode:
        sys.exit(f"\nFalló: {' '.join(map(str, cmd[:4]))}\n{r.stdout or ''}{r.stderr or ''}")
    return (r.stdout or "").strip()


def private(files: list[str]) -> list[str]:
    """Lo que no tendría que salir de esta PC. Nunca muestra el valor, solo dónde está."""
    out = []
    for f in files:
        if BAD_FILES.search(f):
            out.append(f"{f}: este archivo no se publica")
            continue
        data = (ROOT / f).read_bytes()
        for what, rx in (("parece una clave", KEYS), ("dato personal", PERSONAL)):
            if f == "motor/miniaudio.h" and rx is PERSONAL:
                continue  # el mail de contacto de su autor, público en su licencia
            if m := rx.search(data):
                out.append(f"{f}:{data.count(b'\n', 0, m.start()) + 1}: {what}")
    return out


def check() -> None:
    run("git", "add", "-A")
    files = [f for f in run("git", "-c", "core.quotepath=off", "ls-files").splitlines() if (ROOT / f).is_file()]
    if bad := private(files):
        sys.exit("\nNo se publicó nada. Hay que sacar esto antes:\n  " + "\n  ".join(bad))
    print(f"Control de privacidad: {len(files)} archivos, nada raro.")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    if sys.argv[1:] == ["--controlar"]:
        return check()
    if len(sys.argv) != 3 or not re.fullmatch(r"\d+\.\d+\.\d+", sys.argv[1]):
        sys.exit(__doc__)
    version, notes = sys.argv[1], sys.argv[2].strip()
    gh = os.environ.get("GH") or shutil.which("gh") or sys.exit("Falta gh: https://cli.github.com")
    text = INIT.read_text("utf-8")
    repo = re.search(r'REPO = "([\w.-]+/[\w.-]+)"', text)
    if not repo:
        sys.exit("Falta decir el repositorio en REPO, en karaoke/__init__.py")
    run(gh, "auth", "status")
    tags = run(gh, "release", "list", "--repo", repo[1], "--json", "tagName", "--jq", ".[].tagName").splitlines()
    nums = [tuple(map(int, re.findall(r"\d+", t))) for t in tags]
    if nums and tuple(map(int, version.split("."))) <= max(nums):
        sys.exit(f"La versión tiene que ser más nueva que la publicada ({'.'.join(map(str, max(nums)))})")

    INIT.write_text(re.sub(r'__version__ = "[\d.]+"', f'__version__ = "{version}"', text), "utf-8", newline="\n")
    check()
    print("Armando el instalador…", flush=True)
    run(sys.executable, ROOT / "instalador/armar.py", show=True)
    run("git", "add", "-A")
    if run("git", "status", "--porcelain"):
        run("git", "commit", "-m", f"KaraokeH {version}", "-m", notes)
    print("Subiendo…", flush=True)
    run("git", "push", "-u", "origin", "HEAD")
    run(gh, "release", "create", f"v{version}", ROOT / "instalador/salida/KaraokeH-Instalador.exe", "--repo", repo[1],
        "--title", f"KaraokeH {version}", "--notes", notes, "--target", run("git", "rev-parse", "HEAD"), show=True)
    print(f"\nPublicada. Para instalar desde cero:\nhttps://github.com/{repo[1]}/releases/latest/download/KaraokeH-Instalador.exe"
          f"\n\nEn una hora, más o menos, GitHub le suma KaraokeH-Mac.dmg y KaraokeH-Linux.tar.gz. Si alguno falla, avisa acá:"
          f"\nhttps://github.com/{repo[1]}/actions")


if __name__ == "__main__":
    main()
