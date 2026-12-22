"""La primera vez (y después de algunas actualizaciones): baja las librerías que le tocan a esta PC, comprueba la placa
de video y deja listos los modelos de IA. Lo abre KaraokeH.exe (o karaokeh, en Linux) en la versión instalada.

En Windows corre antes de que haya nada instalado: solo usa lo que trae Python. Si se corta, sigue desde donde quedó.
En Linux el paquete ya trae todas las librerías menos PyTorch, que con CUDA no entra en lo que deja subir GitHub: acá se
baja solo eso, a la carpeta ia/, con las versiones y las huellas que fijó el armado (torch-cu128.lock...).
python -m karaoke.preparar [--sin-ventana [--sin-modelos] | --modelos voz letra ...]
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

from .actualizar import UV
from .config import ROOT, home, settings

RUNTIME = ROOT / "runtime"
PY = RUNTIME / ("python.exe" if sys.platform == "win32" else "bin/python3")
LOCK = ROOT / "requisitos.lock"
IA = ROOT / "ia"  # Linux: PyTorch va aparte del resto, así una versión nueva de la app no lo vuelve a bajar
# copia de LOCK al terminar: KaraokeH.exe los compara para saber si falta preparar
DONE = (IA if sys.platform == "linux" else RUNTIME) / "listo.lock"
PC = DONE.with_name("pc.json")  # al lado: en Linux runtime/ es otro en cada versión
LOG = home() / "preparar.log"
TORCH = "2.11.0"
INDEX = "https://download.pytorch.org/whl/"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
Say = Callable[[float | None, str], None]  # (avance de 0 a 1 o None, texto)
_running: list[subprocess.Popen] = []  # lo que está bajando: se corta si se cierra la ventana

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
    linux = sys.platform == "linux"
    if number(gpu["driver"]) < (525 if linux else 528):  # lo mínimo que pide CUDA 12 en cada sistema
        if 0 < gpu["cap"] < 5:
            return "cpu"  # placa muy vieja: no hay driver que la salve
        where = ("el administrador de controladores de tu Linux" if linux else "nvidia.com/drivers o la app de NVIDIA")
        raise Trouble(f"El driver de la placa {gpu['name']} es viejo ({gpu['driver']}).\nActualizalo desde "
                      f"{where}, y después tocá Reintentar.")
    if gpu["cap"] >= 7:
        return "cu128"
    return "cu126" if gpu["cap"] >= 5 else "cpu"


# ---------------------------------------------------------------- librerías
def uv(args: list[str], say: Say, text: str, gb: float) -> None:
    """Corre uv mostrando el avance aproximado, por lo que se va ocupando en el disco."""
    cmd = [str(UV), "pip", "install", "--python", str(PY), "--break-system-packages", *args]
    before = shutil.disk_usage(ROOT).free
    out: list[str] = []
    p = subprocess.Popen(cmd, env=env(), cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    _running.append(p)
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
    text = "Bajando el motor de IA" + (" para tu placa de video" if variant != "cpu" else "")
    if sys.platform == "linux":  # ahí las librerías de NVIDIA son paquetes aparte: el candado de cada placa los trae a todos
        new = IA.with_name("ia.nueva")
        shutil.rmtree(new, ignore_errors=True)
        uv(["--no-deps", "--require-hashes", "--torch-backend", variant, "--target", str(new), "-r",
            str(ROOT / f"torch-{variant}.lock")], say, text, 0.8 if variant == "cpu" else 6.8)
        shutil.rmtree(IA, ignore_errors=True)
        new.replace(IA)
        return
    uv(["--no-deps", "--index-url", INDEX + variant, f"torch=={TORCH}+{variant}"], say, text,
       0.7 if variant == "cpu" else 4.4)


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
        raise Trouble(f"Hacen falta {need} GB libres en el disco {ROOT.drive or 'de tu carpeta personal.'} "
                      "Hacé lugar y tocá Reintentar.")
    if sys.platform != "linux":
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
        raise Trouble(f"Hacen falta 4 GB libres en el disco {settings.models_dir.drive or 'de tu carpeta personal'} "
                      "para los modelos de IA.")
    p = subprocess.Popen([str(PY), "-m", "karaoke.preparar", "--modelos", *todo], env=env(), cwd=str(ROOT),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                         creationflags=NO_WINDOW)
    _running.append(p)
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
def guarded(say: Say, with_models: bool = True) -> str:
    """Corre todo y devuelve el problema en palabras, o ''."""
    try:
        libraries(say)
        if with_models:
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


def window_qt() -> int:
    """La misma ventana en Linux: ahí Qt ya viene en el paquete, y el Tk del Python portátil dibuja letras de los años 90."""
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont, QIcon
    from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QProgressBar, QPushButton, QVBoxLayout, QWidget

    state: dict = {"p": None, "text": "", "end": None, "code": 1}

    class Window(QWidget):
        def closeEvent(self, e) -> None:  # noqa: N802 - así lo llama Qt
            if state["end"] is None and QMessageBox.question(
                    self, "KaraokeH", "Todavía falta para poder cantar.\n\n¿Cerrar igual? La próxima vez sigue desde "
                    "donde quedó.") != QMessageBox.StandardButton.Yes:
                e.ignore()

    qt = QApplication(sys.argv[:1])
    qt.setApplicationName("KaraokeH")
    qt.setDesktopFileName("karaokeh")
    qt.setWindowIcon(QIcon(str(Path(__file__).parent / "app/bin/karaokeh.ico")))
    w = Window()
    w.setWindowTitle("Preparando KaraokeH")
    w.setFixedSize(640, 340)
    w.setStyleSheet("QWidget { background: #0b0711; color: white } QProgressBar { background: #241a33; border: 0 }"
                    "QProgressBar::chunk { background: #ff3d7f }"
                    "QPushButton { background: #ff3d7f; border: 0; padding: 8px 20px }")
    box = QVBoxLayout(w)
    box.setContentsMargins(40, 28, 40, 24)
    box.setSpacing(12)

    def label(text: str, size: int, color: str = "white", bold: bool = False) -> QLabel:
        t = QLabel(text)
        t.setWordWrap(True)
        t.setFont(QFont(t.font().family(), size, QFont.Weight.Bold if bold else QFont.Weight.Normal))
        t.setStyleSheet(f"color: {color}")
        box.addWidget(t)
        return t

    label("Preparando KaraokeH", 20, bold=True)
    label("Esto se baja una sola vez y puede tardar un rato largo, según tu internet. Podés seguir usando la PC.", 10,
          "#b9aecb")
    box.addSpacing(10)
    what = label("", 12)
    bar = QProgressBar()
    bar.setTextVisible(False)
    bar.setFixedHeight(12)
    box.addWidget(bar)
    box.addStretch()
    retry = QPushButton("Reintentar")
    box.addWidget(retry)

    def say(p: float | None, text: str) -> None:
        state["p"], state["text"] = p, text

    def start() -> None:
        state.update(p=None, text="Empezando…", end=None)
        threading.Thread(target=lambda: state.update(end=guarded(say)), daemon=True).start()

    def tick() -> None:
        end, p = state["end"], state["p"]
        if end == "":
            state["code"] = 0
            qt.quit()
            return
        retry.setVisible(bool(end))
        bar.setVisible(not end)
        bar.setRange(0, 0 if p is None else 1000)  # sin avance conocido: la barra va y viene
        bar.setValue(int((p or 0) * 1000))
        what.setText(end or state["text"] + (f"  {p:.0%}" if p is not None else ""))
        what.setStyleSheet("color: " + ("#ffd23d" if end else "white"))

    retry.clicked.connect(start)
    timer = QTimer()
    timer.timeout.connect(tick)
    start()
    tick()
    timer.start(100)
    w.show()
    qt.exec()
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


def only_one() -> bool:
    """Una sola preparación a la vez."""
    if sys.platform == "win32":
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = ctypes.c_void_p
        only_one.mutex = k.CreateMutexW(None, False, "KaraokeH.Preparar")
        return ctypes.get_last_error() != 183
    import fcntl

    home().mkdir(parents=True, exist_ok=True)
    only_one.lock = open(home() / "preparar.lock", "w")  # noqa: SIM115 - queda abierto mientras dure la preparación
    try:
        fcntl.flock(only_one.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def main() -> int:
    a = sys.argv[1:]
    if a[:1] == ["--modelos"]:
        fetch_models(a[1:])
        return 0
    if not only_one():
        return 1
    if sys.platform == "win32":
        die_together()
    if a[:1] == ["--sin-ventana"]:
        err = guarded(lambda p, t: print(t, "" if p is None else f"{p:.0%}", flush=True), "--sin-modelos" not in a)
        print(err or "listo", flush=True)
        return int(bool(err))
    try:
        code = window() if sys.platform == "win32" else window_qt()
    except Exception:  # noqa: BLE001 - a Qt le falta algo del sistema: 1 es "lo cerraron", y karaokeh no avisaría
        import traceback

        log(traceback.format_exc())
        code = 3
    for p in _running:  # en Windows los corta el sistema (die_together)
        if p.poll() is None:
            p.kill()
    os._exit(code)  # si se cerró a mitad de camino, no espera a la descarga


if __name__ == "__main__":
    sys.exit(main())
