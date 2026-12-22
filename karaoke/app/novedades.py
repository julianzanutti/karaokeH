"""El aviso de versión nueva en la pantalla: mira, pregunta, baja y deja al instalador trabajando. Y después de
actualizar, las novedades de la versión (karaoke/cambios.json), una vez sola; siempre a mano en Ajustes."""
from __future__ import annotations

import json
import logging
import sys
import threading
from pathlib import Path

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from .. import __version__, actualizar

log = logging.getLogger("karaoke.novedades")


class News(QObject):
    changed = Signal()
    ask = Signal(str, str)
    quit = Signal()
    _result = Signal(object, bool)  # lo que encontró (o un error), si lo pidió alguien
    _step = Signal(float)
    _ready = Signal(object)
    showNotes = Signal()  # se acaba de actualizar: mostrar qué hay de nuevo

    def __init__(self, app: QObject):
        super().__init__(app)
        self.app = app
        self.new: dict | None = None
        self.busy = ""
        self._result.connect(self._checked)
        self._step.connect(self._progress)
        self._ready.connect(self._launch)

    found = Property(bool, lambda s: bool(s.new), notify=changed)
    button = Property(str, lambda s: s.busy or ("Actualizar" if s.new else "Buscar"), notify=changed)
    text = Property(str, lambda s: f"Versión nueva: {s.new['version']}" if s.new else "Actualizaciones", notify=changed)

    history = Property("QVariant", lambda s: s._history(), constant=True)
    version = Property(str, lambda s: __version__, constant=True)

    @staticmethod
    def _history() -> list[dict]:
        try:
            return json.loads((Path(__file__).resolve().parent.parent / "cambios.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def start(self) -> None:
        loc = self.app.local
        seen = loc.get("seen_version")
        if seen != __version__:
            # sin versión anotada pero con ajustes guardados = venía de una versión de antes de las novedades
            updated = bool(seen) or any(k != "seen_version" for k in loc)
            loc["seen_version"] = __version__
            self.app.save_local()
            if updated and self._history():
                QTimer.singleShot(1500, self.showNotes.emit)
        if actualizar.installed():
            QTimer.singleShot(8000, lambda: self._check(False))  # después de abrir: no demora el arranque

    def _check(self, asked: bool) -> None:
        def work() -> None:
            try:
                out = actualizar.latest()
            except Exception as e:  # noqa: BLE001 - sin internet también se canta
                log.warning("No se pudo mirar si hay versión nueva: %s", e)
                out = e
            self._result.emit(out, asked)
            try:
                actualizar.renew_ytdlp()
            except Exception as e:  # noqa: BLE001
                log.warning("No se pudo renovar yt-dlp: %s", e)

        threading.Thread(target=work, daemon=True).start()

    def _checked(self, out: object, asked: bool) -> None:
        self.busy = ""
        self.new = out if isinstance(out, dict) else None
        self.changed.emit()
        if asked and not self.new:
            self.app.toast("No se pudo mirar: fijate la conexión" if isinstance(out, Exception)
                           else f"Ya tenés la última versión ({__version__})")
        elif self.new and not asked:
            self.app.toast(f"Hay una versión nueva de KaraokeH ({self.new['version']}): se actualiza desde Ajustes, {'Esta Mac' if sys.platform == 'darwin' else 'Esta PC'}")

    @Slot()
    def press(self) -> None:
        if self.busy:
            return
        if self.new:
            self.ask.emit(f"¿Actualizar a la {self.new['version']}?",
                          (self.new["notes"][:400] + "\n\n" if self.new["notes"] else "") +
                          "KaraokeH se cierra, se actualiza y se vuelve a abrir. Los temas y puntajes no se tocan.")
        elif not actualizar.installed():
            self.app.toast("Esta es la copia de desarrollo: se actualiza desde su carpeta")
        else:
            self.busy = "Buscando…"
            self.changed.emit()
            self._check(True)

    @Slot()
    def install(self) -> None:
        if self.busy or not self.new:
            return
        self.busy, new = "Bajando…", self.new
        self.changed.emit()

        def work() -> None:
            last = -1

            def say(p: float) -> None:
                nonlocal last
                if int(p * 100) != last:
                    last = int(p * 100)
                    self._step.emit(p)

            try:
                self._ready.emit(actualizar.unpack(actualizar.download(new, say)))
            except Exception as e:  # noqa: BLE001
                log.warning("No se pudo bajar la versión nueva: %s", e)
                self._ready.emit(None)

        threading.Thread(target=work, daemon=True).start()

    def _progress(self, p: float) -> None:
        self.busy = f"Bajando {p:.0%}" if p < 1 else "Preparando…"
        self.changed.emit()

    def _launch(self, setup: object) -> None:
        if setup:
            try:
                actualizar.launch(setup)
                self.quit.emit()
                return
            except OSError as e:
                log.warning("No se pudo abrir el instalador: %s", e)
        self.busy = ""
        self.changed.emit()
        self.app.toast("No se pudo actualizar. Probá de nuevo en un rato.")
