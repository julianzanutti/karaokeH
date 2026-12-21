"""La primera vez (y después de algunas actualizaciones): baja las librerías que le tocan a esta PC, comprueba la placa
de video y deja listos los modelos de IA. Lo abre KaraokeH.exe en la versión instalada.

Corre antes de que haya nada instalado: solo usa lo que trae Python. Si se corta, sigue desde donde quedó.
python -m karaoke.preparar [--sin-ventana | --modelos voz letra ...]
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

from .config import ROOT, home, settings

RUNTIME = ROOT / "runtime"
PY = RUNTIME / ("python.exe" if sys.platform == "win32" else "bin/python3")
LOCK = ROOT / "requisitos.lock"
DONE = RUNTIME / "listo.lock"  # copia de LOCK al terminar: KaraokeH.exe los compara para saber si falta preparar
PC = RUNTIME / "pc.json"
LOG = home() / "preparar.log"
TORCH = "2.11.0"
INDEX = "https://download.pytorch.org/whl/"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
Say = Callable[[float | None, str], None]  # (avance de 0 a 1 o None, texto)

GPU_TEST = """
import torch
assert torch.cuda.is_available(), "PyTorch no ve la placa"
x = torch.randn(1, 8, 4096, device="cuda", dtype=torch.float16)
y = torch.nn.Conv1d(8, 8, 3).cuda().half()(x)
torch.fft.rfft(y.float()).abs().sum().item()
p = torch.cuda.get_device_properties(0)
print("OK|%s|%.1f" % (p.name, p.total_memory / 2**30))
"""


class Trouble(Exception):
    """Algo que se le puede explicar a quien está instalando."""


def log(text: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + text + "\n")
    except OSError:
        pass


def env() -> dict[str, str]:
    e = {k: v for k, v in os.environ.items() if not k.upper().startswith(("UV_", "PIP_", "PYTHON"))}
    return {**e, "UV_CACHE_DIR": str(RUNTIME / "descargas"), "UV_NO_CONFIG": "1", "UV_HTTP_TIMEOUT": "120",
            "PYTHONNOUSERSITE": "1", "PYTHONUTF8": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}


# ---------------------------------------------------------------- qué placa hay
def number(s: str) -> float:
    m = re.match(r"\d+(\.\d+)?", s)
    return float(m.group()) if m else 0.0


def nvidia() -> dict | None:
    """La placa NVIDIA y su driver, o None."""
    exe = shutil.which("nvidia-smi") or str(Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/nvidia-smi.exe")

    def ask(fields: str) -> list[str]:
        try:
            r = subprocess.run([exe, f"--query-gpu={fields}", "--format=csv,noheader,nounits"], capture_output=True,
                               text=True, timeout=30, creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            return []
        line = r.stdout.strip().splitlines()[:1] if r.returncode == 0 else []
        return [x.strip() for x in line[0].split(",")] if line else []

    base = ask("name,driver_version")
    if len(base) != 2:
        return None
    cap = ask("compute_cap")  # los drivers viejos no conocen esta pregunta
    return {"name": base[0], "driver": base[1], "cap": number(cap[0]) if cap else 0.0}


def choose(gpu: dict | None) -> str:
    """Qué PyTorch le toca: cu128 (GTX 16 y RTX), cu126 (GTX 900 y 1000) o cpu."""
    if not gpu:
        return "cpu"
    if number(gpu["driver"]) < 528:
        if 0 < gpu["cap"] < 5:
            return "cpu"  # placa muy vieja: no hay driver que la salve
        raise Trouble(f"El driver de la placa {gpu['name']} es viejo ({gpu['driver']}).\nActualizalo desde "
                      "nvidia.com/drivers o la app de NVIDIA, y después tocá Reintentar.")
    if gpu["cap"] >= 7:
        return "cu128"
    return "cu126" if gpu["cap"] >= 5 else "cpu"


# ---------------------------------------------------------------- librerías
def uv(args: list[str], say: Say, text: str, gb: float) -> None:
    """Corre uv mostrando el avance aproximado, por lo que se va ocupando en el disco."""
    cmd = [str(ROOT / "uv.exe"), "pip", "install", "--python", str(PY), "--break-system-packages", *args]
    before = shutil.disk_usage(ROOT).free
    out: list[str] = []
    p = subprocess.Popen(cmd, env=env(), cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    reader = threading.Thread(target=lambda: out.extend(p.stdout), daemon=True)
    reader.start()
    best = 0.0
    while p.poll() is None:
        best = max(best, min(0.98, (before - shutil.disk_usage(ROOT).free) / 2**30 / gb))
        say(best, text)
        time.sleep(0.5)
    reader.join(5)
    log("".join(out))
    if p.returncode:
        tail = "".join(out)[-2500:]
        if re.search(r"os error 112|no space|not enough space", tail, re.I):
            raise Trouble("No alcanza el espacio en el disco. Hacé lugar y tocá Reintentar.")
        if re.search(r"dns|connect|timed? ?out|network|error sending request|failed to (fetch|download)", tail, re.I):
            raise Trouble("Se cortó la conexión a internet. Lo que ya bajó queda guardado: tocá Reintentar.")
        raise Trouble(f"No se pudieron instalar las librerías. El detalle está en:\n{LOG}")


def torch_install(variant: str, say: Say) -> None:
    uv(["--no-deps", "--index-url", INDEX + variant, f"torch=={TORCH}+{variant}"], say,
       "Bajando el motor de IA" + (" para tu placa de video" if variant != "cpu" else ""), 0.7 if variant == "cpu" else 4.4)


def gpu_works() -> tuple[str, float] | None:
    r = subprocess.run([str(PY), "-c", GPU_TEST], env=env(), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=NO_WINDOW)
    line = next((x for x in r.stdout.splitlines() if x.startswith("OK|")), "")
    if not line:
        log("La placa no pasó la prueba:\n" + r.stderr[-2000:])
        return None
    _, name, vram = line.split("|")
    return name, float(vram)


def libraries(say: Say) -> None:
    say(None, "Mirando la placa de video…")
    gpu = nvidia()
    variant = choose(gpu)
    log(f"placa: {gpu} -> {variant}")
    need = 9 if variant != "cpu" else 5
    if not DONE.exists() and not (RUNTIME / "Lib/site-packages/torch").exists() \
            and shutil.disk_usage(ROOT).free < need * 2**30:
        raise Trouble(f"Hacen falta {need} GB libres en el disco {ROOT.drive} Hacé lugar y tocá Reintentar.")
    uv(["--require-hashes", "-r", str(LOCK)], say, "Bajando las librerías", 1.4)
    torch_install(variant, say)
    vram = 0.0
    if variant != "cpu":
        say(None, "Probando la placa de video…")
        ok = gpu_works()
        if ok:
            vram = ok[1]
        else:
            variant = "cpu"
            torch_install("cpu", say)
    pc = {"variant": variant, "gpu": gpu["name"] if gpu and variant != "cpu" else "", "vram": vram}
    PC.write_text(json.dumps(pc, ensure_ascii=False), encoding="utf-8")
    defaults(pc)
    say(None, "Ordenando…")
    shutil.rmtree(RUNTIME / "descargas", ignore_errors=True)
    shutil.copyfile(LOCK, DONE)


def defaults(pc: dict) -> None:
    """Una PC sin placa (o con una chica) arranca con ajustes que se banca. Nunca pisa los que ya había."""
    settings.ensure_dirs()
    f = settings.data_dir / "settings.json"
    if f.exists():
        return
    small = {"separation": "rapida", "whisper_model": "large-v3-turbo"}
    if pc["variant"] == "cpu":
        f.write_text(json.dumps({**small, "lite_mode": True}), "utf-8")
    elif pc["vram"] < 5:
        f.write_text(json.dumps(small), "utf-8")


# ---------------------------------------------------------------- modelos
def wanted() -> list[str]:
    """Los modelos que usa cualquier tema. El de coros y Whisper se bajan recién si hacen falta."""
    from .prefs import CHOICES

    try:
        p = json.loads((settings.data_dir / "settings.json").read_text("utf-8"))
    except (OSError, ValueError):
        p = {}
    voice, band = (p.get(k) if p.get(k) in CHOICES[k] else d for k, d in (("ai_voice", "voz"), ("ai_band", "banda")))
    return [band, "letra"] if p.get("separation") == "rapida" else [voice, band, "letra"]


def models(say: Say) -> None:
    from .ia import pesos

    todo = [n for n in wanted() if not pesos.ready(settings.models_dir, n)]
    if not todo:
        return
    if shutil.disk_usage(settings.models_dir).free < 4 * 2**30:
        raise Trouble(f"Hacen falta 4 GB libres en el disco {settings.models_dir.drive} para los modelos de IA.")
    p = subprocess.Popen([str(PY), "-m", "karaoke.preparar", "--modelos", *todo], env=env(), cwd=str(ROOT),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                         creationflags=NO_WINDOW)
    for line in p.stdout:
        if line.startswith("@"):
            part, text = line[1:].rstrip().split("|", 1)
            say(float(part) if part else None, text)
        else:
            log(line.rstrip())
    if p.wait():
        raise Trouble("No se pudieron bajar los modelos de IA. Fijate la conexión y tocá Reintentar: sigue desde donde "
                      "quedó.")


def fetch_models(names: list[str]) -> None:
    """Corre en otro proceso, con las librerías ya instaladas."""
    from .ia import pesos

    for k, n in enumerate(names, 1):
        what, last = f"{pesos.MODELS[n]['label']} ({k} de {len(names)})", [0.0]

        def say(p: float) -> None:
            if p >= 1:
                print(f"@|Acomodando el {what}", flush=True)
            elif time.time() - last[0] > 0.3:
                last[0] = time.time()
                print(f"@{p:.4f}|Bajando el {what}", flush=True)

        pesos.ensure(settings.models_dir, n, say)


# ---------------------------------------------------------------- la ventana
def guarded(say: Say) -> str:
    """Corre todo y devuelve el problema en palabras, o ''."""
    try:
        libraries(say)
        models(say)
        return ""
    except Trouble as e:
        log(f"PROBLEMA: {e}")
        return str(e)
    except Exception as e:  # noqa: BLE001
        import traceback

        log(traceback.format_exc())
        return f"Algo falló: {e}\nEl detalle está en {LOG}"


def window() -> int:
    import tkinter as tk

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass
    ink, panel, accent, soft = "#0b0711", "#241a33", "#ff3d7f", "#b9aecb"
    w = tk.Tk()
    z = w.winfo_fpixels("1i") / 96
    W, H, pad = int(640 * z), int(340 * z), int(40 * z)
    w.title("Preparando KaraokeH")
    w.geometry(f"{W}x{H}+{(w.winfo_screenwidth() - W) // 2}+{(w.winfo_screenheight() - H) // 2}")
    w.resizable(False, False)
    w.configure(bg=ink)
    try:
        w.iconbitmap(str(Path(__file__).parent / "app/bin/karaokeh.ico"))
    except tk.TclError:
        pass

    def label(text: str, size: int, color: str, bold: bool = False) -> tk.Label:
        t = tk.Label(w, text=text, bg=ink, fg=color, font=("Segoe UI", size, "bold" if bold else "normal"), anchor="w",
                     justify="left", wraplength=W - 2 * pad)
        t.pack(fill="x", padx=pad)
        return t

    tk.Frame(w, bg=ink, height=int(28 * z)).pack()
    label("Preparando KaraokeH", 20, "white", True)
    label("Esto se baja una sola vez y puede tardar un rato largo, según tu internet. Podés seguir usando la PC.", 10, soft)
    tk.Frame(w, bg=ink, height=int(22 * z)).pack()
    what = label("Empezando…", 12, "white")
    bar = tk.Canvas(w, height=int(12 * z), bg=panel, highlightthickness=0)
    bar.pack(fill="x", padx=pad, pady=int(12 * z))
    fill = bar.create_rectangle(0, 0, 0, 0, fill=accent, width=0)
    buttons = tk.Frame(w, bg=ink)
    buttons.pack(fill="x", padx=pad, side="bottom", pady=int(24 * z))
    state: dict = {"p": None, "text": "Empezando…", "end": None, "code": 1}

    def say(p: float | None, text: str) -> None:
        state["p"], state["text"] = p, text

    def start() -> None:
        retry.pack_forget()
        what.configure(fg="white")
        state.update(p=None, text="Empezando…", end=None)
        threading.Thread(target=lambda: state.update(end=guarded(say)), daemon=True).start()
        tick()

    retry = tk.Button(buttons, text="Reintentar", command=start, bg=accent, fg="white", activebackground=accent, bd=0,
                      activeforeground="white", relief="flat", font=("Segoe UI", 11, "bold"), padx=int(18 * z), pady=int(5 * z))

    def tick() -> None:
        end = state["end"]
        if end == "":
            state["code"] = 0
            w.destroy()
            return
        if end:
            what.configure(text=end, fg="#ffd23d")
            bar.coords(fill, 0, 0, 0, 0)
            retry.pack(side="left")
            return
        width, h, p = bar.winfo_width(), bar.winfo_height(), state["p"]
        what.configure(text=state["text"] + (f"  {p:.0%}" if p is not None else ""))
        if p is None:
            x = (time.time() % 1.4) / 1.4 * width * 1.3 - width * 0.3
            bar.coords(fill, x, 0, x + width * 0.3, h)
        else:
            bar.coords(fill, 0, 0, width * p, h)
        w.after(60, tick)

    def close() -> None:
        from tkinter import messagebox

        if state["end"] is not None or messagebox.askyesno(
                "KaraokeH", "Todavía falta para poder cantar.\n\n¿Cerrar igual? La próxima vez sigue desde donde quedó."):
            w.destroy()

    w.protocol("WM_DELETE_WINDOW", close)
    start()
    w.mainloop()
    return state["code"]


def die_together() -> None:
    """Si se cierra la ventana, que no queden descargas trabajando a escondidas."""
    from ctypes import wintypes as W

    class Limits(ctypes.Structure):
        _fields_ = [("a", ctypes.c_int64 * 2), ("flags", W.DWORD), ("b", ctypes.c_size_t * 2), ("c", W.DWORD),
                    ("d", ctypes.c_size_t), ("e", W.DWORD * 2), ("io", ctypes.c_uint64 * 6), ("f", ctypes.c_size_t * 4)]

    k = ctypes.WinDLL("kernel32")
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = W.HANDLE
    k.SetInformationJobObject.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD]
    k.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
    lim = Limits()
    lim.flags = 0x2000  # KILL_ON_JOB_CLOSE
    die_together.job = job = k.CreateJobObjectW(None, None)
    k.SetInformationJobObject(job, 9, ctypes.byref(lim), ctypes.sizeof(lim))
    k.AssignProcessToJobObject(job, k.GetCurrentProcess())


def main() -> int:
    a = sys.argv[1:]
    if a[:1] == ["--modelos"]:
        fetch_models(a[1:])
        return 0
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = ctypes.c_void_p
    main.mutex = k.CreateMutexW(None, False, "KaraokeH.Preparar")  # una sola a la vez
    if ctypes.get_last_error() == 183:
        return 1
    die_together()
    if a[:1] == ["--sin-ventana"]:
        err = guarded(lambda p, t: print(t, "" if p is None else f"{p:.0%}", flush=True))
        print(err or "listo", flush=True)
        return int(bool(err))
    os._exit(window())  # si se cerró a mitad de camino, no espera a la descarga


if __name__ == "__main__":
    sys.exit(main())
