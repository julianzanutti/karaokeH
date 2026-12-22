"""Pruebas de la versión para Linux que se pueden hacer en cualquier sistema (lo demás lo prueba GitHub: linux.yml)."""
from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "instalador")]
import armar  # noqa: E402
from karaoke import actualizar, config, preparar  # noqa: E402

LINUX = ROOT / "instalador/linux"
QML = ROOT / "karaoke/app/qml"
only_linux = pytest.mark.skipif(sys.platform != "linux", reason="solo en Linux")
quiet = lambda p, t: None  # noqa: E731


def qt(code: str, *args: object) -> subprocess.CompletedProcess:
    """Aparte: en un mismo proceso no pueden convivir las aplicaciones de Qt de las distintas pruebas."""
    return subprocess.run([sys.executable, "-c", code, *map(str, args)], capture_output=True, text=True, cwd=ROOT,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen"}, timeout=60)


@pytest.fixture()
def linux(monkeypatch, tmp_path):
    """Como si la app corriera en Linux, con una carpeta personal vacía."""
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for k in ("XDG_DATA_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path


# ---------------------------------------------------------------- carpetas
def test_data_goes_to_the_xdg_folder(linux, monkeypatch, tmp_path):
    (tmp_path / "instalado").touch()
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", "C:/otra")  # de un Wine, por ejemplo: en Linux no cuenta
    assert config.home() == linux / ".local/share/KaraokeH"
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "datos"))
    assert config.home() == tmp_path / "datos/KaraokeH"


def test_music_folder_in_the_language_of_the_system(linux):
    assert config.music() == linux  # sin carpeta de música: la personal
    (linux / "Music").mkdir()
    assert config.out_root() == linux / "Music"
    (linux / "Música").mkdir()
    (linux / ".config").mkdir()
    (linux / ".config/user-dirs.dirs").write_text(
        '# comentario\nXDG_DOWNLOAD_DIR="$HOME/Descargas"\nXDG_MUSIC_DIR="$HOME/Música"\n', "utf-8")
    assert config.out_root() == linux / "Música"
    (linux / "Música").rmdir()  # la borró: no se inventa una carpeta
    assert config.out_root() == linux / "Music"


def test_cuda_libraries_are_loaded_before_whisper(linux, monkeypatch):
    for f in ("cublas/lib/libcublas.so.12", "cublas/lib/libcublasLt.so.12", "cudnn/lib/libcudnn.so.9", "nccl/lib/libnccl.so.2"):
        (linux / "nvidia" / f).parent.mkdir(parents=True, exist_ok=True)
        (linux / "nvidia" / f).touch()
    seen = []
    monkeypatch.setattr(sys, "path", [str(linux)])
    monkeypatch.setattr(ctypes, "CDLL", lambda p, mode=0: seen.append(Path(p).name))
    monkeypatch.setattr(config, "cuda_available", lambda: False)
    config.prepare_cuda_dlls()
    assert not seen  # sin placa no se toca nada
    monkeypatch.setattr(config, "cuda_available", lambda: True)
    config.prepare_cuda_dlls()
    assert seen == ["libcublas.so.12", "libcudnn.so.9"]


# ---------------------------------------------------------------- la primera vez
def test_old_driver_says_what_to_do_in_linux(linux):
    card = lambda d, cap=0.0: {"name": "GTX 1060", "driver": d, "cap": cap}  # noqa: E731
    assert preparar.choose(card("525.60.13", 6.1)) == "cu126"  # en Windows todavía sería viejo
    with pytest.raises(preparar.Trouble) as e:
        preparar.choose(card("470.256.02", 6.1))
    assert "Linux" in str(e.value) and "app de NVIDIA" not in str(e.value)


@pytest.fixture()
def package(linux, monkeypatch, tmp_path):
    """La carpeta de la app instalada en Linux, con uv de mentira."""
    app = tmp_path / "app"
    (app / "runtime").mkdir(parents=True)
    (app / "requisitos.lock").write_text("candados")
    for k, v in {"ROOT": app, "RUNTIME": app / "runtime", "LOCK": app / "requisitos.lock", "IA": app / "ia",
                 "DONE": app / "ia/listo.lock", "PC": app / "ia/pc.json"}.items():
        monkeypatch.setattr(preparar, k, v)
    monkeypatch.setattr(preparar, "nvidia", lambda: None)
    monkeypatch.setattr(preparar.settings, "data_dir", tmp_path / "library")
    monkeypatch.setattr(preparar.settings, "models_dir", tmp_path / "models")
    calls = []

    def uv(args, say, text, gb):
        calls.append(args)
        new = Path(args[args.index("--target") + 1])
        (new / "torch").mkdir(parents=True)

    monkeypatch.setattr(preparar, "uv", uv)
    return app, calls


def test_first_run_only_downloads_pytorch(package, tmp_path):
    app, calls = package
    preparar.libraries(quiet)
    assert len(calls) == 1 and calls[0][-1] == str(app / "torch-cpu.lock")
    assert {"--require-hashes", "--no-deps"} <= set(calls[0]) and calls[0][calls[0].index("--torch-backend") + 1] == "cpu"
    assert (app / "ia/torch").is_dir() and not (app / "ia.nueva").exists()
    assert (app / "ia/listo.lock").read_text() == "candados"  # lo que compara karaokeh para no preparar de nuevo
    assert json.loads((app / "ia/pc.json").read_text("utf-8"))["variant"] == "cpu"
    assert json.loads((tmp_path / "library/settings.json").read_text("utf-8"))["separation"] == "rapida"


def test_an_update_does_not_forget_what_suits_this_machine(package, monkeypatch):
    from karaoke import prefs

    assert preparar.DONE.parent == preparar.PC.parent
    app, _ = package
    monkeypatch.setattr(prefs, "ROOT", app)
    preparar.libraries(quiet)
    shutil.rmtree(app / "runtime")  # lo que hace instalar.sh --actualizar: runtime/ es otro, ia/ queda
    assert prefs.machine_defaults()["separation"] == "rapida"  # "Ajustes de fábrica", en una PC sin placa


def test_where_the_notes_are_kept():
    """Con las rutas de verdad, no las de la prueba de arriba."""
    code = "import sys; sys.platform = 'linux'; from karaoke import preparar as P; print(P.PC.relative_to(P.ROOT).as_posix())"
    assert qt(code).stdout.strip() == "ia/pc.json"


def test_a_window_that_cannot_open_is_not_a_closed_window(tmp_path):
    """karaokeh toma el 1 como "lo cerraron" y no dice nada: si a Qt le falta un paquete, tiene que salir otro número."""
    code = """
import sys
from pathlib import Path
from karaoke import preparar as P
def broken():
    raise ImportError("libEGL.so.1: cannot open shared object file")
P.sys.platform, P.only_one, P.window_qt, P.LOG = "linux", lambda: True, broken, Path(sys.argv[1])
sys.argv = sys.argv[:1]
P.main()
"""
    assert qt(code, tmp_path / "preparar.log").returncode == 3
    assert "libEGL.so.1" in (tmp_path / "preparar.log").read_text("utf-8")
    assert re.search(r"0\) ;; 1\|130\|143\) exit 1 ;; \*\) caida", (LINUX / "karaokeh").read_text("utf-8"))


def test_a_cut_download_keeps_what_was_working(package, monkeypatch):
    app, _ = package
    (app / "ia").mkdir()
    (app / "ia/de-antes").touch()

    def cut(*a):
        raise preparar.Trouble("Se cortó")

    monkeypatch.setattr(preparar, "uv", cut)
    with pytest.raises(preparar.Trouble):
        preparar.libraries(quiet)
    assert (app / "ia/de-antes").exists() and not (app / "ia/listo.lock").exists()


def test_window_retries_and_finishes():
    code = """
import sys
from karaoke import preparar as P
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QPushButton, QLabel
tries = []
def fake(say, with_models=True):
    tries.append(1); say(0.5, "Bajando")
    return "Se cortó la conexión" if len(tries) == 1 else ""
P.guarded = fake
def press():
    w = QApplication.topLevelWidgets()[0]
    assert any("Se cortó" in x.text() for x in w.findChildren(QLabel))
    w.findChild(QPushButton).click()
run = QApplication.exec
QApplication.exec = staticmethod(lambda: (QTimer.singleShot(400, press), run())[1])
sys.exit(P.window_qt() * 10 + len(tries))
"""
    r = qt(code)
    assert r.returncode == 2, r.stderr  # terminó bien (0) al segundo intento


# ---------------------------------------------------------------- actualizarse
def test_update_opens_the_package_and_runs_its_installer(linux, monkeypatch, tmp_path):
    src = tmp_path / "KaraokeH"
    src.mkdir()
    (src / "instalar.sh").write_text("echo hola")
    setup = tmp_path / "bajado/KaraokeH-9.0.0.tar.gz"
    setup.parent.mkdir()
    with tarfile.open(setup, "w:gz") as t:
        t.add(src, "KaraokeH")

    def tar(cmd, **k):  # el tar de verdad se prueba en GitHub: el de Windows entiende otras rutas
        assert cmd[:2] == ["tar", "-xzf"]
        with tarfile.open(cmd[2]) as t:
            t.extractall(cmd[4], filter="data")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    ran = []
    monkeypatch.setattr(subprocess, "run", tar)
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: ran.append((cmd, k)))
    monkeypatch.setattr(actualizar, "home", lambda: tmp_path)
    script = actualizar.unpack(setup)
    assert script == setup.parent / "KaraokeH/instalar.sh" and not setup.exists()
    actualizar.launch(script)
    cmd, k = ran[0]
    assert cmd == ["bash", str(script), "--actualizar"]
    assert k["start_new_session"] and Path(k["cwd"]) == tmp_path  # sigue cuando la app se cierra, y borra su carpeta


def test_a_broken_package_is_reported(linux, monkeypatch, tmp_path):
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 2, "", "gzip: roto"))
    with pytest.raises(RuntimeError, match="roto"):
        actualizar.unpack(tmp_path / "x.tar.gz")


def test_other_systems_run_what_they_download(monkeypatch, tmp_path):
    for p in ("win32", "darwin"):
        monkeypatch.setattr(sys, "platform", p)
        assert actualizar.unpack(tmp_path / "x") == tmp_path / "x"


def test_news_unpacks_before_closing_the_app(monkeypatch, tmp_path):
    from PySide6.QtCore import QObject

    from karaoke.app import novedades

    parent, seen = QObject(), []

    class Now:  # el hilo corre en el momento
        def __init__(self, target, daemon):
            self.start = target

    monkeypatch.setattr(novedades.threading, "Thread", Now)
    monkeypatch.setattr(actualizar, "download", lambda new, say: (say(0.5), seen.append(news.busy), say(1.0),
                                                                  seen.append(news.busy), tmp_path / "x.tar.gz")[-1])
    monkeypatch.setattr(actualizar, "unpack", lambda p: p.with_name("instalar.sh"))
    monkeypatch.setattr(actualizar, "launch", lambda p: seen.append(p.name))
    news = novedades.News(parent)
    news.quit.connect(lambda: seen.append("cerrar"))
    news.new = {"version": "9.0.0"}
    news.install()
    assert seen == ["Bajando 50%", "Preparando…", "instalar.sh", "cerrar"]


# ---------------------------------------------------------------- la ventana y el sonido
def test_microphone_error_does_not_talk_about_windows(linux):
    from types import SimpleNamespace

    from karaoke.app.microfonos import Mics

    m = Mics(SimpleNamespace(k=SimpleNamespace(ke_mic_open=lambda d, c: -1)))
    m.use(["dev:1:mix"])
    assert "Sonido" in m.error and "Windows" not in m.error


@only_linux
def test_only_one_window(monkeypatch):
    from karaoke.app import __main__ as app

    monkeypatch.setattr(os, "getuid", lambda: 987654)  # para no chocar con una app abierta
    assert not app.already_open_linux()
    bell = app.main.bell
    assert app.already_open_linux()  # la segunda toca el timbre y se va
    bell.accept()[0].close()
    bell.close()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows no guarda el puerto")
def test_same_port_after_reopening():
    from karaoke.app.enlace import free_port

    port = free_port(28765)
    with socket.socket() as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0", port))
        s.listen()
        assert free_port(port) == port + 1  # ocupado de verdad
        c = socket.create_connection(("127.0.0.1", port))
        s.accept()[0].close()  # el que corta primero es el que queda "en espera"
        c.close()
    assert free_port(port) == port


# ---------------------------------------------------------------- letras e íconos
def test_every_icon_has_a_drawing_outside_windows():
    theme = (QML / "Theme.qml").read_text("utf-8")
    table = {int(a, 16): int(b, 16) for a, b in re.findall(r"(0xE\w{3}): (0xE\w{3})", theme)}
    used = {int(c, 16): f.name for f in QML.glob("*.qml") if f.name != "Theme.qml"
            for c in re.findall(r"0x[Ee][0-9A-Fa-f]{3}\b", f.read_text("utf-8"))}
    assert not {f"{c:#x} ({f})" for c, f in used.items() if c not in table}, "falta en `glyphs`, en Theme.qml"
    font = QML / "fonts/MaterialIcons-Regular.ttf"
    if font.exists():  # en GitHub: los dibujos tienen que estar en la letra que va en el paquete
        r = qt("import sys; from PySide6.QtGui import QGuiApplication, QRawFont; a = QGuiApplication([]); "
               "f = QRawFont(sys.argv[1], 20); print('faltan:', *[c for c in sys.argv[2:] if not f.supportsCharacter(int(c))])",
               font, *table.values())
        assert r.stdout.strip() == "faltan:", r.stdout + r.stderr


@pytest.mark.parametrize("system, face, mono, pc", [("windows", "Bahnschrift", "Consolas", "PC"),
                                                    ("osx", "Avenir Next Condensed", "Menlo", "Mac"),
                                                    ("linux", "Roboto Condensed", "DejaVu Sans Mono", "PC")])
def test_theme_loads_in_every_system(tmp_path, system, face, mono, pc):
    (tmp_path / "Theme.qml").write_text((QML / "Theme.qml").read_text("utf-8").replace("Qt.platform.os", f'"{system}"'), "utf-8")
    (tmp_path / "qmldir").write_text("singleton Theme 1.0 Theme.qml\n")
    (tmp_path / "Main.qml").write_text('import QtQuick\nItem { property string out: [Theme.display, Theme.mono, Theme.pc, '
                                       'Theme.faces.display, Theme.faces.serif, Theme.linuxFonts.length, '
                                       'Theme.linuxFonts[0].source, Theme.glyph(0xE713)].join("|") }\n')
    code = """
import sys
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent, QQmlEngine
qt = QGuiApplication([]); e = QQmlEngine(); c = QQmlComponent(e, QUrl.fromLocalFile(sys.argv[1])); o = c.create()
print(o.property("out") if o else c.errorString())
"""
    r = qt(code, tmp_path / "Main.qml")
    out = r.stdout.strip().split("|")
    assert out[:4] == [face, mono, pc, face], r.stdout + r.stderr
    assert out[5] == "10" and out[6].endswith("fonts/Roboto-Regular.ttf") == (system == "linux")
    assert int(out[7]) == (0xE713 if system == "windows" else 0xE8B8)


# ---------------------------------------------------------------- el paquete
def test_locks_leave_out_only_what_each_pytorch_adds():
    lib = "numpy==2.5.5 \\\n    --hash=sha256:aa \\\n    --hash=sha256:bb\n"
    cpu = lib + "torch==2.11.0+cpu \\\n    --hash=sha256:cc\n"
    cuda = "numpy==2.5.5 \\\n    --hash=sha256:aa\nnvidia-cublas-cu12==12.8 \\\n    --hash=sha256:dd\ntorch==2.11.0+cu128 \\\n    --hash=sha256:ee\n"
    base, extra = armar.split_locks({"cpu": cpu, "cu128": cuda})
    assert base == lib
    assert extra["cpu"] == "torch==2.11.0+cpu \\\n    --hash=sha256:cc\n"
    assert list(armar.blocks(extra["cu128"])) == ["nvidia-cublas-cu12", "torch"]
    with pytest.raises(SystemExit):  # dos numpy distintos en el mismo Python
        armar.split_locks({"cpu": cpu, "cu128": cuda.replace("2.5.5", "2.6.0")})


def test_saved_locks_match_the_windows_versions():
    saved = sorted((LINUX / "candados").glob("todo-*.lock"))
    if not saved:
        pytest.skip("todavía no hay candados guardados: los resuelve el armado")
    assert [p.stem for p in saved] == ["todo-cpu", "todo-cu126", "todo-cu128"]
    windows = armar.blocks((ROOT / "instalador/requisitos.lock").read_text("utf-8"))
    for p in saved:
        for name, b in armar.blocks(p.read_text("utf-8")).items():
            if name in windows and name != "torch":
                assert b.split()[0] == windows[name].split()[0], f"{p.name}: hay que renovar los candados (ver armar_linux.sh)"


def test_readme_asks_for_the_same_packages_as_the_script():
    script = (LINUX / "paquetes.sh").read_text("utf-8")
    cmds = [" ".join(re.findall(r'"([^"]*)"', b)) for b in re.findall(r'echo ("sudo (?:.*\\\n)*.*)', script)]
    readme = (LINUX / "LEEME.txt").read_text("utf-8")
    assert [c.split()[1] for c in cmds] == ["apt", "dnf", "pacman"]
    assert all(c in readme for c in cmds)
    # el reproductor de video de Qt no abre sin libva: se pide en todas, y --faltan lo mira
    assert all(re.search(r" libva2? ", c) and re.search(r" libdrm2? ", c) for c in cmds)
    assert "plugins/multimedia/libffmpeg" in script
    assert "en prueba" in readme.splitlines()[0]


def test_nothing_passes_for_an_open_app_while_updating():
    """instalar.sh da por abierta a la app si algo corre desde runtime/: decide con el mismo control con que espera, y
    probar.sh no pregunta con ese Python."""
    body = (LINUX / "instalar.sh").read_text("utf-8").split("main() {", 1)[1]
    assert len(re.findall(r"\babierta\b", body)) == 1 and "while abierta; do" in body
    ask = re.search(r"^contesta\(\) \{.*?^\}", (LINUX / "probar.sh").read_text("utf-8"), re.S | re.M)[0]
    assert "$PY" not in ask and "runtime" not in ask


def test_workflow_publishes_what_the_updater_looks_for():
    yaml = pytest.importorskip("yaml")
    w = yaml.safe_load((ROOT / ".github/workflows/linux.yml").read_text("utf-8"))
    last = w["jobs"]["linux"]["steps"][-1]
    assert "KaraokeH-Linux.tar.gz" in last["run"] and "tag_name" in last["if"]  # solo si es una versión publicada
    assert 'KIND = {"darwin": ".dmg", "linux": ".tar.gz"}' in (ROOT / "karaoke/actualizar.py").read_text("utf-8")


@pytest.mark.skipif(sys.platform == "win32", reason="en Windows «bash» puede ser cualquier cosa")
def test_scripts_are_valid():
    for f in (*LINUX.glob("*.sh"), LINUX / "karaokeh"):
        assert subprocess.run(["bash", "-n", str(f)]).returncode == 0 and b"\r" not in f.read_bytes(), f.name
