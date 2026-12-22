"""La toma: lo que se acaba de cantar o tocar queda grabado, con la música y la voz aparte, para escucharse y (si gustó)
guardarlo en un archivo. Se tiene una sola, la última: la que sigue la pisa."""
from __future__ import annotations

import logging
import shutil
import subprocess
import threading
import time
import wave
from array import array
from pathlib import Path
from typing import Any

from PySide6.QtCore import Property, QObject, QTimer, Signal, Slot

from ..config import OUT, ffmpeg_exe, last_words, out_root

log = logging.getLogger("karaoke.tomas")
MIN = 10.0  # segundos: menos que eso no es una toma, es una prueba
ROOM = 1.5e9  # lugar en el disco que tiene que haber para empezar a grabar
UNDO = 1 / 0.7  # el motor graba un poco más bajo para que nada sature


def split(src: Path, folder: Path, rate: int, late: float) -> float:
    """Separa la grabación (música y voz juntas, en 4 canales) en dos archivos. `late`: lo que tarda la voz en llegar
    desde que el cantante escucha la música; se le descuenta, así quedan juntas como se cantó."""
    # Sin numpy a propósito: en la pantalla son 100 MB de memoria para algo que se hace una vez por tema. Cada cuadro
    # son dos números de 32 bits, el par de la música y el de la voz: con saltear de a uno quedan separados.
    n = src.stat().st_size // 8
    skip = max(0, min(n - 1, round(late * rate)))
    for name, side, start in (("instrumental", 0, 0), ("vocals", 1, skip)):
        tmp = folder / f"{name}.part"
        with wave.open(str(tmp), "wb") as w, src.open("rb") as f:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(rate)
            f.seek(start * 8)
            for i in range(start, n, rate * 10):
                w.writeframes(array("I", f.read(min(n - i, rate * 10) * 8))[side::2].tobytes())
            if start:
                w.writeframes(bytes(start * 4))
        tmp.replace(folder / f"{name}.wav")
    return n / rate


def save(folder: Path, out: Path, voice: float, music: float, fmt: str, title: str, artist: str) -> Path:
    from ..mezcla import FORMATS  # estos traen numpy: recién al guardar
    from ..sonido import NO_WINDOW

    ext, codec = FORMATS.get(fmt, FORMATS["mp3"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out = out.with_name(f"{out.name}.{ext}")
    k = 2
    while out.exists():  # cada toma es otra: no se pisa la de ayer
        out = out.with_name(f"{out.stem.rsplit(' (', 1)[0] if k > 2 else out.stem} ({k}).{ext}")
        k += 1
    tmp = out.with_suffix(".tmp")
    chain = (f"[0:a]volume={music * UNDO:.3f}[a];[1:a]volume={voice * UNDO:.3f}[b];"
             "[a][b]amix=inputs=2:normalize=0,alimiter=limit=0.95:level=0[m]")
    r = subprocess.run([ffmpeg_exe(), "-y", "-v", "error", "-i", str(folder / "instrumental.wav"), "-i",
                        str(folder / "vocals.wav"), "-filter_complex", chain, "-map", "[m]", "-ar", "44100", *codec[:-2],
                        "-metadata", f"title={title}", "-metadata", f"artist={artist}", *codec[-2:], str(tmp)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if r.returncode:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(last_words(r.stderr) or "no se pudo escribir")
    tmp.replace(out)
    return out


class Take(QObject):
    changed = Signal()
    moved = Signal()  # avanzó la reproducción
    _done = Signal(str, "QVariant")  # terminó el hilo de fondo: qué, dato

    def __init__(self, app: Any):
        super().__init__(app)
        self.app = app
        self.dir = Path(app.s.data_dir) / "tomas"
        self.rec: dict | None = None  # lo que se está grabando
        self.info: dict = {}  # la toma lista: {"sid", "title", "artist", "who", "seconds"}
        self.busy = ""
        self.playing = False
        self.voice, self.music = 1.0, 1.0
        self._jobs = 0
        self._done.connect(self._finished)
        self._tick = QTimer(self)
        self._tick.setInterval(100)
        self._tick.timeout.connect(self._step)

    recording = Property(bool, lambda s: s.rec is not None, notify=changed)
    songId = Property(int, lambda s: s.info.get("sid", 0), notify=changed)
    take = Property("QVariant", lambda s: s.info, notify=changed)
    working = Property(str, lambda s: s.busy, notify=changed)
    isPlaying = Property(bool, lambda s: s.playing, notify=changed)
    voiceLevel = Property(float, lambda s: s.voice, notify=changed)
    musicLevel = Property(float, lambda s: s.music, notify=changed)
    position = Property(float, lambda s: min(s.app.motor.position, s.app.motor.duration) if s.playing else 0.0, notify=moved)
    duration = Property(float, lambda s: float(s.info.get("seconds", 0)), notify=changed)

    # ---- grabar ----
    def start(self, song: dict, who: str, voices: list[int], own: float = 0.0) -> bool:
        """voices: las voces abiertas del motor. own: la demora que se le ajustó a mano al micrófono."""
        self.stop_play()
        if self.rec or self.busy == "armando" or not voices:
            return False
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            if shutil.disk_usage(self.dir).free < ROOM:
                return False
        except OSError:
            return False
        m = self.app.motor
        if m.k.ke_rec_start(str(self.dir / "toma.pcm").encode()) != 0:
            log.warning("No se pudo empezar a grabar en %s", self.dir)
            return False
        late = max(m.k.ke_voice_latency(v) for v in voices) + own
        self.rec = {"sid": song.get("id", 0), "title": song.get("track") or song.get("title") or "Tema",
                    "artist": song.get("artist") or "", "who": who, "late": late, "rate": m.k.ke_rate()}
        self.changed.emit()
        return True

    def stop(self) -> None:
        if not self.rec:
            return
        info, self.rec = self.rec, None
        secs = self.app.motor.k.ke_rec_stop()
        raw = self.dir / "toma.pcm"
        if secs < MIN:
            raw.unlink(missing_ok=True)
            self.changed.emit()
            return
        self.busy = "armando"
        self.changed.emit()

        def work() -> None:
            try:
                info["seconds"] = split(raw, self.dir, info["rate"], info["late"])
                raw.unlink(missing_ok=True)
                self._done.emit("armada", info)
            except (OSError, ValueError) as e:
                log.warning("No se pudo armar la toma: %s", e)
                self._done.emit("fallo", "")

        self._run(work)

    def _run(self, work: Any) -> None:
        threading.Thread(target=work, daemon=True, name="toma").start()

    def _finished(self, what: str, data: Any) -> None:
        self.busy = ""
        if what == "armada":
            self.info = dict(data)
        elif what == "guardada":
            self.app._saved("take", data)
        elif what == "error":
            self.app.toast(f"No se pudo guardar la grabación: {data}")
        self.changed.emit()

    # ---- escucharse ----
    @Slot()
    def play(self) -> None:
        if self.playing:
            self.stop_play()
            return
        if not self.info or self.busy == "armando" or self.app.stage.state != "off":
            return
        self.app.preview_stop()

        def ready(err: str) -> None:
            if err:
                if err != "cancelado":
                    self.app.toast("No se pudo abrir la grabación")
                return
            m = self.app.motor
            self.playing = True
            m.loop()
            m.metro(False)
            m.warp(0, 1)
            self.app.push_mix()
            m.seek(0)
            m.play()
            self._tick.start()
            self.changed.emit()

        self.app.loader.load_files("toma", self.dir, ["vocals", "instrumental"], "wav", ready)

    @Slot(float)
    def seek(self, t: float) -> None:
        if self.playing:
            self.app.motor.seek(max(0.0, min(self.duration - 0.5, t)))
            self.moved.emit()

    @Slot(str, float)
    def setLevel(self, what: str, v: float) -> None:
        setattr(self, "voice" if what == "voice" else "music", round(v, 2))
        self.app.push_mix()
        self.changed.emit()

    def mix(self) -> dict[str, float]:
        """Las perillas del motor mientras suena la toma."""
        return {"guide": self.voice * UNDO, "other": self.music * UNDO, "master": float(self.app.mix.get("master", 1))}

    def _step(self) -> None:
        if self.app.motor.ended:
            self.stop_play()
        self.moved.emit()

    @Slot()
    def stop_play(self) -> None:
        if self.playing:
            self.playing = False
            self._tick.stop()
            self.app.motor.pause()
            self.app.loader.release()
            self.app.push_mix()
            self.changed.emit()

    @Slot()
    def saveFile(self) -> None:
        """La toma con los volúmenes elegidos, en el formato de Ajustes."""
        if not self.info or self.busy:
            return
        from ..daw import safe_name

        p, i = self.app.prefs, dict(self.info)
        try:
            root = out_root(p.get("out_dir", ""))
        except RuntimeError as e:
            self.app.toast(str(e))
            return
        name = f"{i['artist']} - {i['title']}" if i["artist"] else i["title"]
        name = safe_name(f"{name} ({i['who']}, {time.strftime('%d-%m-%Y')})" if i["who"] else f"{name} ({time.strftime('%d-%m-%Y')})")
        out, fmt, v, m = root / OUT["take"] / name, p.get("mix_format", "mp3"), self.voice, self.music
        self.busy = "guardando"
        self.changed.emit()

        def work() -> None:
            try:
                self._done.emit("guardada", str(save(self.dir, out, v, m, fmt, i["title"], i["who"] or i["artist"])))
            except (RuntimeError, OSError) as e:
                self._done.emit("error", str(e))

        self._run(work)
