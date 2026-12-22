"""La pantalla y el cerebro son dos procesos: si la IA está trabajando a fondo, la pantalla no se traba.

Cerebro: prende `python -m karaoke` escondido y lo apaga al salir. Api: pedidos HTTP sin frenar la pantalla.
Sala: el WebSocket de la noche (cola, celulares, voz de los celulares) con reconexión.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QByteArray, QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QAbstractSocket, QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest
from PySide6.QtWebSockets import QWebSocket

from ..actualizar import ytdlp_path
from ..config import ROOT, Settings


def free_port(want: int) -> int:
    """El puerto pedido o el primero libre que le siga."""
    for p in range(want, want + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if sys.platform == "win32":
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:  # recién cerrada, el puerto queda un minuto "en espera": sin esto cambiaría y los celulares no la encuentran
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("0.0.0.0", p))
                return p
            except OSError:
                continue
    raise RuntimeError("No hay ningún puerto libre")


def _tie_to_us(proc: subprocess.Popen) -> Any:
    """Windows cierra el cerebro si la pantalla se cierra como sea (hasta si se cuelga)."""
    if sys.platform != "win32":
        return None
    import ctypes as C
    from ctypes import wintypes as W

    class Basic(C.Structure):
        _fields_ = [("a", C.c_int64), ("b", C.c_int64), ("LimitFlags", W.DWORD), ("c", C.c_size_t), ("d", C.c_size_t),
                    ("e", W.DWORD), ("f", C.c_size_t), ("g", W.DWORD), ("h", W.DWORD)]

    class Ext(C.Structure):
        _fields_ = [("Basic", Basic), ("io", C.c_uint64 * 6), ("p", C.c_size_t), ("j", C.c_size_t), ("k", C.c_size_t),
                    ("l", C.c_size_t)]

    k = C.WinDLL("kernel32", use_last_error=True)
    k.CreateJobObjectW.restype = W.HANDLE
    k.CreateJobObjectW.argtypes = [C.c_void_p, W.LPCWSTR]
    k.SetInformationJobObject.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD]
    k.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
    job = k.CreateJobObjectW(None, None)
    info = Ext()
    info.Basic.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    k.SetInformationJobObject(job, 9, C.byref(info), C.sizeof(info))
    k.AssignProcessToJobObject(job, W.HANDLE(int(proc._handle)))  # noqa: SLF001
    return job


class Brain:
    """El proceso de la IA y el servidor para los celulares."""

    def __init__(self, s: Settings):
        self.s = s
        self.port = free_port(s.port)
        self.mic_port = free_port(max(s.mic_port, self.port + 1)) if s.mic_port else 0
        self.proc: subprocess.Popen | None = None
        self._job = None
        self.started = 0.0

    def start(self) -> None:
        logs = self.s.data_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        log = logs / "cerebro.log"
        if log.exists() and log.stat().st_size > 2_000_000:
            log.replace(logs / "cerebro.anterior.log")
        exe = Path(sys.executable)
        if exe.stem.lower() == "pythonw":
            exe = exe.with_name("python.exe")
        env = {**os.environ, "KARAOKE_DATA_DIR": str(self.s.data_dir), "KARAOKE_MODELS_DIR": str(self.s.models_dir),
               "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
               "OMP_NUM_THREADS": str(max(1, (os.cpu_count() or 4) - 1)), "KARAOKE_PARENT": str(os.getpid()),
               "PYTORCH_ENABLE_MPS_FALLBACK": "1"}
        if new := ytdlp_path():  # lo que baja de YouTube se renueva solo
            env["PYTHONPATH"] = str(new)
        flags = 0x08000000 if sys.platform == "win32" else 0  # sin ventana
        with open(log, "ab") as f:
            self.proc = subprocess.Popen(
                [str(exe), "-m", "karaoke", "--port", str(self.port), "--mic-port", str(self.mic_port)],
                cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=f, creationflags=flags)
        self._job = _tie_to_us(self.proc)
        self.started = time.time()

    def alive(self) -> bool:
        return bool(self.proc and self.proc.poll() is None)

    def should_restart(self) -> bool:
        """Se cayó y hay que prenderlo de nuevo. Si salió porque ya hay otro cerebro con la misma biblioteca (código 4),
        se reintenta cada 30 s y no cada 3 (el otro puede tardar en cerrarse)."""
        if self.alive():
            return False
        code = self.proc.poll() if self.proc else None
        if code == 4 and time.time() - self.started < 30:
            return False
        return True

    def stop(self) -> None:
        if self.alive():
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class Api(QObject):
    """Pedidos al cerebro. La respuesta llega a `ok(datos)` o a `err(texto)`."""

    def __init__(self, port: int, parent: QObject | None = None):
        super().__init__(parent)
        self.base = f"http://127.0.0.1:{port}"
        self.net = QNetworkAccessManager(self)
        self.net.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.on_error: Callable[[str], None] = lambda text: None

    def __call__(self, method: str, path: str, body: Any = None, ok: Callable[[Any], None] | None = None,
                 err: Callable[[str], None] | None = None) -> None:
        req = QNetworkRequest(QUrl(self.base + path))
        req.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/json")
        data = QByteArray(json.dumps(body if body is not None else {}, ensure_ascii=False).encode())
        if method == "GET":
            r = self.net.get(req)
        else:
            r = self.net.sendCustomRequest(req, method.encode(), data)

        def done() -> None:
            raw = bytes(r.readAll().data())
            try:
                val = json.loads(raw) if raw else None
            except ValueError:
                val = None
            if r.error() == QNetworkReply.NetworkError.NoError:
                if ok:
                    ok(val)
            else:
                text = val.get("detail") if isinstance(val, dict) else None
                (err or self.on_error)(str(text or "No se pudo hablar con el cerebro del karaoke"))
            r.deleteLater()

        r.finished.connect(done)

    def get(self, path: str, ok: Callable[[Any], None], err: Callable[[str], None] | None = None) -> None:
        self("GET", path, None, ok, err)


class Room(QObject):
    message = Signal(dict)
    voice = Signal(int, int, bytes)  # celular, frecuencia, muestras int16
    status = Signal(bool)

    def __init__(self, port: int, parent: QObject | None = None):
        super().__init__(parent)
        self.url = QUrl(f"ws://127.0.0.1:{port}/ws")
        self.ws = QWebSocket(parent=self)
        self.ws.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        self.ws.connected.connect(self._up)
        self.ws.disconnected.connect(self._down)
        self.ws.textMessageReceived.connect(lambda t: self.message.emit(json.loads(t)))
        self.ws.binaryMessageReceived.connect(self._binary)
        self.retry = QTimer(self)
        self.retry.setInterval(400)
        self.retry.timeout.connect(self._open)
        self.ok = False
        self._pending: list[tuple[float, str]] = []

    def start(self) -> None:
        self._open()
        self.retry.start()

    def _open(self) -> None:
        if self.ws.state() == QAbstractSocket.SocketState.UnconnectedState:
            self.ws.open(self.url)

    def _up(self) -> None:
        self.ok = True
        self.retry.stop()
        self.send({"type": "hello", "role": "tv"})
        for at, t in self._pending:
            if time.monotonic() - at < 10:  # lo que se pidió hace más ya no va: arrancaría un tema a destiempo
                self.ws.sendTextMessage(t)
        self._pending.clear()
        self.status.emit(True)

    def _down(self) -> None:
        if self.ok:
            self.ok = False
            self.status.emit(False)
        self.retry.start()

    def _binary(self, data: QByteArray) -> None:
        b = bytes(data.data())
        if len(b) > 8:
            self.voice.emit(int.from_bytes(b[:4], "little"), int.from_bytes(b[4:8], "little"), b[8:])

    def send(self, msg: dict[str, Any]) -> None:
        t = json.dumps(msg, ensure_ascii=False)
        if self.ok:
            self.ws.sendTextMessage(t)
        else:
            self._pending.append((time.monotonic(), t))

    def stop(self) -> None:
        self.retry.stop()
        self.ws.abort()
