"""KaraokeH: python -m karaoke.app"""
from __future__ import annotations

import argparse
import ctypes
import logging
import os
import sys
from pathlib import Path


def already_open() -> bool:
    """Si KaraokeH ya está abierto, lo trae al frente en vez de abrir otro."""
    k, u = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.windll.user32
    k.CreateMutexW.restype = ctypes.c_void_p
    main.mutex = k.CreateMutexW(None, False, "KaraokeH.App")
    if ctypes.get_last_error() != 183:  # ERROR_ALREADY_EXISTS
        return False
    u.FindWindowW.restype = ctypes.c_void_p
    h = u.FindWindowW(None, "KaraokeH")
    if h:
        u.ShowWindow(ctypes.c_void_p(h), 5)
        u.SetForegroundWindow(ctypes.c_void_p(h))
    return True


def already_open_linux() -> bool:
    """Lo mismo en Linux: la primera deja un timbre (un socket con nombre que no ocupa lugar en el disco) y la que llega
    después lo toca y se va."""
    import socket

    name = f"\0karaokeh-{os.getuid()}"
    main.bell = s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.bind(name)
    except OSError:
        try:
            s.connect(name)
        except OSError:
            main.bell = None  # no contesta nadie: mejor abrir que quedarse afuera
        return main.bell is not None
    s.listen(4)
    s.setblocking(False)
    return False


def linux_window(window) -> None:
    """Atiende el timbre (trae la ventana al frente) y pide que la pantalla no se apague mientras KaraokeH esté abierto."""
    from PySide6.QtCore import QSocketNotifier, Qt
    from PySide6.QtDBus import QDBusConnection, QDBusMessage

    def ring(*_) -> None:
        try:
            main.bell.accept()[0].close()
        except OSError:
            return
        window.setWindowStates(window.windowStates() & ~Qt.WindowState.WindowMinimized)
        window.raise_()
        window.requestActivate()

    if main.bell:
        main.notifier = QSocketNotifier(main.bell.fileno(), QSocketNotifier.Type.Read)
        main.notifier.activated.connect(ring)
    ask = QDBusMessage.createMethodCall("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver",
                                        "org.freedesktop.ScreenSaver", "Inhibit")
    ask.setArguments(["KaraokeH", "Karaoke en pantalla"])
    QDBusConnection.sessionBus().send(ask)  # vale hasta que la app se cierra


def main() -> int:
    ap = argparse.ArgumentParser(prog="karaokeh", description="KaraokeH")
    ap.add_argument("--data-dir", type=Path, help="carpeta de los temas (por defecto, library/)")
    ap.add_argument("--page", default="Songs", help="pantalla con la que arranca")
    ap.add_argument("--windowed", action="store_true", help="en ventana")
    ap.add_argument("--software", action="store_true", help="dibujar sin placa de video")
    a = ap.parse_args()
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("KaraokeH.App")
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000003)  # que la PC no se duerma en plena noche
        if already_open():
            return 0
    elif sys.platform == "darwin":
        import subprocess

        # que la Mac no se duerma ni apague la pantalla mientras KaraokeH esté abierto
        subprocess.Popen(["caffeinate", "-dimsu", "-w", str(os.getpid())], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    elif sys.platform == "linux" and already_open_linux():
        return 0
    if a.software:
        os.environ["QT_QUICK_BACKEND"] = "software"
    os.environ.setdefault("QT_MEDIA_BACKEND", "ffmpeg")
    os.environ.setdefault("QML_DISABLE_DISK_CACHE", "0")

    from PySide6.QtCore import QtMsgType, QUrl, qInstallMessageHandler
    from PySide6.QtGui import QGuiApplication, QIcon
    from PySide6.QtQml import QQmlApplicationEngine

    from ..config import settings

    if a.data_dir:
        settings.data_dir = a.data_dir
    settings.ensure_dirs()
    logs = settings.data_dir / "logs"
    logs.mkdir(exist_ok=True)
    try:  # el de la vez anterior queda: si la app se cerró sola, el motivo está ahí
        (logs / "pantalla.log").replace(logs / "pantalla.anterior.log")
    except OSError:
        pass
    handlers: list[logging.Handler] = [logging.FileHandler(logs / "pantalla.log", "w", "utf-8")]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", handlers=handlers)
    import faulthandler

    main.crash = open(logs / "pantalla.log", "a", encoding="utf-8")  # noqa: SIM115 - abierto mientras viva la app
    faulthandler.enable(main.crash)  # si se cae el motor o Qt, queda anotado dónde
    log = logging.getLogger("karaoke.qt")
    level = {QtMsgType.QtDebugMsg: logging.DEBUG, QtMsgType.QtInfoMsg: logging.DEBUG,
             QtMsgType.QtWarningMsg: logging.WARNING}
    qInstallMessageHandler(lambda t, c, m: log.log(level.get(t, logging.ERROR), "%s", m))

    qt = QGuiApplication(sys.argv[:1])
    qt.setApplicationName("KaraokeH")
    qt.setDesktopFileName("karaokeh")  # en Linux, de ahí sale el ícono de la barra
    here = Path(__file__).parent
    qt.setWindowIcon(QIcon(str(here / "bin" / "karaokeh.ico")))

    from .enlace import Brain
    from .nucleo import App

    brain = Brain(settings)
    brain.start()
    app = App(settings, brain.port)
    engine = QQmlApplicationEngine()
    app.engine = engine
    ctx = engine.rootContext()
    ctx.setContextProperty("app", app)
    ctx.setContextProperty("firstPage", a.page)
    ctx.setContextProperty("windowed", a.windowed)
    engine.load(QUrl.fromLocalFile(str(here / "qml" / "Main.qml")))
    if not engine.rootObjects():
        brain.stop()
        return 1
    app.start()
    if sys.platform == "linux":
        linux_window(engine.rootObjects()[0])
    from PySide6.QtCore import QTimer

    watch = QTimer()  # si la IA se cae (por ejemplo, la placa de video se trabó) se vuelve a prender sola
    watch.timeout.connect(lambda: brain.start() if brain.should_restart() else None)
    watch.start(3000)
    code = qt.exec()
    qInstallMessageHandler(lambda *_: None)
    brain.stop()
    app.stop()
    logging.shutdown()
    os._exit(code)  # todo está guardado: no hace falta esperar a que Qt desarme la pantalla


if __name__ == "__main__":
    sys.exit(main())
