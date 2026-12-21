"""El escenario: carga el tema, lo hace sonar, escucha a los que cantan y lleva el puntaje.

La pantalla (QML) llama a frame() en cada cuadro y dibuja lo que sale por las propiedades y las señales.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import Property, QObject, QTimer, QUrl, Signal, Slot

from . import juego as J
from .microfonos import LAG, parse
from .. import correcciones, teoria
from .musico import Chords, Practice, lyric_sections, practice_mix

log = logging.getLogger("karaoke.escenario")


# metrónomo: (agudo del 1, los demás, cuánto dura, forma de onda, volumen)
CLICKS = {"click": (1760.0, 1175.0, 0.045, 0, 0.22), "madera": (1318.0, 880.0, 0.028, 1, 0.3),
          "campana": (2637.0, 1976.0, 0.16, 0, 0.16)}


class Loader(QObject):
    """Deja las pistas de un tema en el motor. Si el tema todavía se está separando, usa las provisorias y después las
    cambia por las definitivas sin cortar."""

    progress = Signal(float, str)

    def __init__(self, app: Any):
        super().__init__(app)
        self.app = app
        self.key: tuple | None = None  # (tema, tono, velocidad) que está cargado o cargando
        self.state = "idle"  # idle | loading | ready | error
        self.live = False  # suena con pistas provisorias
        self.error = ""
        self._keep = False
        self._cb: list[Callable[[str], None]] = []
        self._timer = QTimer(self)
        self._timer.setInterval(25)
        self._timer.timeout.connect(self._poll)

    def load(self, song: dict, key: int, tempo: float, done: Callable[[str], None] | None = None) -> None:
        """done("") cuando está listo, done("motivo") si no se pudo."""
        want = (song["id"], key, tempo)
        if self.key == want and self.state in ("ready", "loading"):
            if done:
                done("") if self.state == "ready" else self._cb.append(done)
            return
        self.cancel()
        self.key, self.state, self.live, self._keep = want, "loading", False, False
        self._cb = [done] if done else []
        self.progress.emit(0.02, "Abriendo el tema")
        if key or tempo != 1:
            self.progress.emit(0.05, "Cambiando el tono" if key else "Cambiando la velocidad")
            self.app.api("POST", f"/api/songs/{song['id']}/variant", {"key": key, "tempo": tempo},
                         lambda v: self._variant(want, v), lambda e: self._fail(want, e))
        else:
            QTimer.singleShot(0, lambda: self._plain(want, self.app.files(song["id"])))

    def _variant(self, want: tuple, v: dict) -> None:
        if self.key == want:
            self._go(Path(self.app.song_folder(want[0])) / v["dir"], v["stems"], want[2])

    def _plain(self, want: tuple, d: dict) -> None:
        if self.key != want:
            return
        have, folder = set(d["stems"]), Path(d["folder"])
        if "vocals" in have and have & {"drums", "instrumental"}:
            self._go(folder / "stems", d["stems"], 1.0)
            self.live = "drums" not in have
        elif d.get("live_seconds"):
            self.live = True
            self.app.motor.follow(folder / "live", float(d["live_seconds"]))
            self._timer.start()
        else:
            self._fail(want, "El tema todavía no está listo")

    def _go(self, folder: Path, stems: list[str], rate: float) -> None:
        m = self.app.motor
        m.load(folder, m.pick(stems), rate)
        self._timer.start()

    def _poll(self) -> None:
        st, p = self.app.motor.load_state()
        if st == 0:
            self.progress.emit(0.1 + 0.9 * p, "Cargando las pistas")
        elif st == 1:
            self._timer.stop()
            self.app.motor.use(keep=self._keep)
            self._keep = False
            self.state = "ready"
            self.progress.emit(1.0, "")
            self._finish("")
        else:
            self._timer.stop()
            if self._keep:  # falló el cambio en caliente: sigue con las provisorias
                self._keep = False
                return
            self._fail(self.key, "No se pudieron leer las pistas del tema")

    def _fail(self, want: tuple | None, text: str) -> None:
        if self.key == want:
            self._timer.stop()
            self.key, self.state, self.error = None, "error", text
            self.progress.emit(0.0, text)
            self._finish(text)

    def _finish(self, text: str) -> None:
        cbs, self._cb = self._cb, []
        for cb in cbs:
            cb(text)

    def song_changed(self, song: dict) -> None:
        """Terminó de separarse el tema que está sonando con pistas provisorias: se cambian por las definitivas."""
        if not self.live or self.state != "ready" or not self.key or self.key[0] != song["id"] or not song.get("done"):
            return
        self.live = False

        d = self.app.files(song["id"])
        if "drums" in d["stems"]:
            self._keep = True
            self._go(Path(d["folder"]) / "stems", d["stems"], 1.0)

    def cancel(self) -> None:
        self._timer.stop()
        if self.state == "loading":
            self.app.motor.k.ke_cancel_load()
            self._finish("cancelado")
        self.key, self.state, self.live = None, "idle", False

    def release(self) -> None:
        self.cancel()
        self.app.motor.unload()


class Stage(QObject):
    changed = Signal()  # cambió algo general (tema, estado, mezcla)
    tChanged = Signal()
    lineChanged = Signal()
    linesChanged = Signal()
    scoresChanged = Signal()
    feed = Signal(int, float, float, int, float, bool)  # carril, altura 0..1 (-1 = calla), acierto, jugador, momento, dorada
    rated = Signal(int, str, str, int)  # jugador, clave, cartel, combo
    turn = Signal("QVariant")  # {"names", "avatar", "color", "joint"}
    count = Signal(int)  # cuenta regresiva del comienzo: 3, 2, 1, 0
    finished = Signal("QVariant")
    closed = Signal()
    syncVideo = Signal(float, bool)  # momento del tema, ¿está sonando?
    chordsChanged = Signal()  # llegaron (o cambiaron) los acordes
    chordChanged = Signal()  # cambió el acorde que suena
    beatChanged = Signal()
    practiceChanged = Signal()  # repetir de A a B, metrónomo

    def __init__(self, app: Any):
        super().__init__(app)
        self.app = app
        self.state = "off"  # off | loading | count | playing | paused
        self.item: dict | None = None
        self.song: dict = {}
        self.setup: dict = {}
        self.players: list[dict] = []
        self.lines: list[dict] = []
        self.own: list[list[int]] = []
        self.perf: J.Performance | None = None
        self.pitch: dict | None = None
        self.lanes: list[dict] = []
        self.scoring = False
        self.offset = 0.0
        self.msg = ""
        self.load_p = 0.0
        self._t = 0.0
        self._line = -1
        self._scores: list[int] = []
        self._open: set[int] = set()
        self._told: Any = None
        self._sent = -2
        self._last = 0.0
        self._rev = -1
        self._gold_t = 0.0
        self._video = ""
        self._lo, self._hi = 50.0, 74.0
        self._finishing = False
        self.last_qid = -1
        self.chords = Chords(None)
        self._cview: dict = self.chords.view()
        self.practice = Practice()
        self._chord = -1
        self._beat = (-1, -1)
        self._sheet = -1
        self._section = ""
        self.end = 0.0
        self.best_before = 0
        self._count_timer = QTimer(self)
        self._count_timer.setSingleShot(True)
        self._count_timer.timeout.connect(self._count_step)
        self._count_n = 0
        self._count_ms = 620
        self._count_meter = 0  # la cuenta va con golpes de metrónomo en este compás (0 = "3, 2, 1" con sonidos)
        self._next: tuple | None = None  # la velocidad que sigue, ya cargándose: (velocidad, ¿lista para usar?)
        self._loop_count = False  # la cuenta es la de una vuelta de la parte que se repite
        self._offset_timer = QTimer(self)
        self._offset_timer.setSingleShot(True)
        self._offset_timer.setInterval(1000)
        self._offset_timer.timeout.connect(self._save_offset)
        app.loader.progress.connect(self._loading)

    # ---- propiedades para la pantalla ----
    active = Property(bool, lambda s: s.state != "off", notify=changed)
    status = Property(str, lambda s: s.state, notify=changed)
    message = Property(str, lambda s: s.msg, notify=changed)
    loadProgress = Property(float, lambda s: s.load_p, notify=changed)
    songInfo = Property("QVariant", lambda s: s.song, notify=changed)
    setupInfo = Property("QVariant", lambda s: s.setup, notify=changed)
    playerList = Property("QVariant", lambda s: s.players, notify=changed)
    laneList = Property("QVariant", lambda s: s.lanes, notify=changed)
    scoringOn = Property(bool, lambda s: s.scoring, notify=changed)
    lyricsOffset = Property(float, lambda s: s.offset, notify=changed)
    video = Property(str, lambda s: s._video, notify=changed)
    duration = Property(float, lambda s: s.app.motor.duration, notify=changed)
    t = Property(float, lambda s: s._t, notify=tChanged)
    line = Property(int, lambda s: s._line, notify=lineChanged)
    lineList = Property("QVariant", lambda s: s.lines, notify=linesChanged)
    scores = Property("QVariant", lambda s: s._scores, notify=scoresChanged)
    instrument = Property(str, lambda s: s.setup.get("instrument", "voz"), notify=changed)
    practicing = Property(bool, lambda s: s.setup.get("instrument", "voz") != "voz", notify=changed)
    chordView = Property("QVariant", lambda s: s._cview, notify=chordsChanged)
    chord = Property(int, lambda s: s._chord, notify=chordChanged)
    sheetLine = Property(int, lambda s: s._sheet, notify=chordChanged)
    section = Property(str, lambda s: s._section, notify=chordChanged)
    beat = Property(int, lambda s: s._beat[0], notify=beatChanged)
    bar = Property(int, lambda s: s._beat[1], notify=beatChanged)
    loopA = Property(float, lambda s: -1.0 if s.practice.a is None else s.practice.a, notify=practiceChanged)
    loopB = Property(float, lambda s: -1.0 if s.practice.b is None else s.practice.b, notify=practiceChanged)
    metroOn = Property(bool, lambda s: s.practice.metro, notify=practiceChanged)
    loopPass = Property(int, lambda s: s.practice.passes, notify=practiceChanged)
    loops = Property("QVariant", lambda s: s._loops(), notify=practiceChanged)
    asking = Property(bool, lambda s: s.practice.ask, notify=practiceChanged)
    hushed = Property(bool, lambda s: s.practice.hush, notify=practiceChanged)
    trainer = Property("QVariant", lambda s: s.practice.train or {}, notify=practiceChanged)
    loopCounting = Property(bool, lambda s: s._loop_count, notify=changed)

    @Property("QVariant", notify=linesChanged)
    def bars(self) -> dict:
        """Barras de notas con la altura ya calculada (0 abajo, 1 arriba)."""
        segs = self.perf.segs if self.perf else []
        key, lo, hi = self.setup.get("key", 0), self._lo, self._hi
        return {"size": 1 / (hi - lo), "segs": [
            {"t0": s["t0"], "t1": s["t1"], "y": max(0.0, min(1.0, (s["m"] + key - lo) / (hi - lo))), "gold": s["gold"],
             "own": self.own[s["line"]] if s["line"] >= 0 else list(range(len(self.players)))} for s in segs]}

    @property
    def multi(self) -> bool:
        return self.setup.get("mode") in ("duo", "relay")

    def _set(self, state: str, msg: str = "") -> None:
        self.state, self.msg = state, msg
        self.changed.emit()

    def _loading(self, p: float, msg: str) -> None:
        if self.state == "loading":
            self.load_p = p
            if msg:
                self.msg = msg
            self.changed.emit()

    # ---- empezar ----
    def start(self, item: dict) -> None:
        app = self.app
        app.preview_stop()
        self.item, self.song = item, item["song"]
        self.last_qid = item["qid"]
        self.setup = setup = item.get("setup") or app.lobby.setup_for(item)
        self.players = []
        for k, sl in enumerate(setup["slots"]):
            p = app.player(sl.get("player_id"))
            src = sl.get("source") or "none"
            self.players.append({
                "id": p["id"] if p else None, "name": p["name"] if p else
                (f"Jugador {k + 1}" if len(setup["slots"]) > 1 else "Invitado"), "avatar": p["avatar"] if p else "👤",
                "color": J.SLOT_COLORS[k], "difficulty": sl.get("difficulty", "normal"), "source": src,
                "nomic": src == "none"})
        self.lines, self.perf, self.lanes, self._scores, self._video = [], None, [], [], ""
        self._loop_count = False
        self.chords, self._chord, self._beat, self._sheet, self._section = Chords(None), -1, (-1, -1), -1, ""
        self._cview = self.chords.view()
        if not item.get("again"):
            self.practice = Practice()
        self.practice.metro = bool(setup.get("metronome", self.practice.metro))
        self._next = None
        self.chordsChanged.emit()
        self.practiceChanged.emit()
        self.load_p = 0.0
        self._line, self._t = -1, 0.0
        self.linesChanged.emit()
        self._set("loading", "Abriendo el tema")
        token = item
        app.detail(self.song["id"], lambda d: self._detail(token, d), fresh=True)

    def _detail(self, token: dict, d: dict) -> None:
        if self.item is not token:
            return
        self._apply(d)
        self.app.loader.load(self.song, int(self.setup.get("key", 0)), float(self.setup.get("tempo", 1)),
                             lambda e: self._loaded(token, e))

    def _apply(self, d: dict) -> None:
        """Letra y notas (al empezar, y de nuevo si llegan las definitivas mientras se canta)."""
        s, pr = self.setup, self.app.prefs
        self.song = self.app.songs_by_id.get(self.song["id"], self.song)
        self._rev = self.song.get("rev", 0)
        self.lines, self.pitch = d["lines"], d["pitch"]
        saved = [ln.get("part") or "a" for ln in self.lines] if s.get("split", "auto") == "auto" and d["duet"] else None
        self.own = J.owners(self.lines, s["mode"], len(self.players), saved, s.get("relay", "stanza"), self.pitch,
                            "stanza" if s.get("split", "auto") == "auto" else s["split"])
        mics = any(not p["nomic"] for p in self.players)
        self.scoring = bool(pr["scoring"] and self.pitch and mics and s.get("instrument", "voz") == "voz")
        self.chords = Chords(d.get("acordes"), int(s.get("key", 0)), int(s.get("capo", 0)),
                             pr.get("chord_names") == "latin",
                             lyric_sections(self.lines, float(self.song.get("duration") or 0), J.chorus_set(self.lines)))
        self._cview = self.chords.view()  # se arma una vez: la pantalla lo lee en cada cuadro
        self._chord = -1
        self.chordsChanged.emit()
        if self.pitch:
            if self.perf:
                self.perf.update(self.lines, self.pitch, self.own)
            else:
                self.perf = J.Performance(self.lines, self.pitch, self.players, self.own, int(s.get("key", 0)),
                                          pr["golden_notes"])
            self._lo, self._hi = J.lane_range(self.perf.segs, int(s.get("key", 0)))
        by_src: dict[str, list[int]] = {}
        for k, p in enumerate(self.players):
            if not p["nomic"]:
                by_src.setdefault(p["source"], []).append(k)
        self.lanes = [{"players": v} for v in by_src.values()] if self.pitch else []
        out = []
        for ln, own in zip(self.lines, self.own):
            joint = len(own) > 1
            out.append({**ln, "own": own, "color": J.JOINT if self.multi and joint else
                        self.players[own[0]]["color"] if own and (self.multi or len(self.players) == 1) else "",
                        "who": "" if not self.multi else "Todos" if len(own) == len(self.players) and joint else
                        " + ".join(self.players[k]["name"] for k in own)})
        self.lines = out
        self.app.motor.fx(pr["noise_gate"], pr["autotune"], J.scale_of(self.pitch, int(s.get("key", 0))))
        self.linesChanged.emit()

    def _loaded(self, token: dict, err: str) -> None:
        if self.item is not token or err == "cancelado":
            return
        if err:
            self._set("loading", err)
            self.app.sfx("error")
            QTimer.singleShot(2600, lambda: self.quit() if self.item is token else None)
            return
        s, app = self.setup, self.app
        song = app.songs_by_id.get(self.song["id"], self.song)
        self.offset = float(song.get("lyrics_offset") or 0)
        self.end = float((song.get("options") or {}).get("end") or 0)
        self._open, self._told, self._sent, self._finishing = set(), None, -2, False
        self._scores = [0] * len(self.players)
        self.best_before = int(song.get("best_score") or 0)
        guide = float(s.get("guide", app.prefs["guide_default"]))
        if s.get("mix"):  # la mezcla que se armó a mano al preparar
            app.set_mix({**s["mix"], "preset": "custom"})
        elif s.get("instrument", "voz") != "voz" and s.get("preset", "karaoke") == "karaoke":
            app.set_mix({**practice_mix(s["instrument"], guide), "preset": "custom"})
        else:
            app.set_mix({**J.preset_mix(s.get("preset", "karaoke"), guide), "preset": s.get("preset", "karaoke")})
        app.mics.use([p["source"] for p in self.players])
        app.motor.k.ke_guard(int(app.prefs["anti_feedback"]), 1)
        app.apply_voice()
        app.motor.seek(float(s.get("start") or 0))
        self._refresh_video()
        app.pads.light(self.players[0]["color"])
        self._notify_phones({"ev": "start", "song": song.get("track") or song.get("title")})
        self._count_n, self._count_ms, self._count_meter = 3, 620, 0
        if s.get("instrument", "voz") != "voz" and self.chords.bpm and app.prefs.get("count_in", True):
            self._count_bars()  # cuenta al tempo del tema, como en un ensayo
        self._prefetch()
        self.practice.reset(float(s.get("start") or 0))
        self._set("count")
        self.scoresChanged.emit()
        self._count_step()

    def _count_bars(self) -> None:
        ch = self.chords
        self._count_meter = ch.meter
        self._count_n = ch.meter * int(self.app.prefs.get("count_bars") or 1)
        self._count_ms = int(60000 / ch.bpm / float(self.setup.get("tempo", 1) or 1))

    def _refresh_video(self) -> None:
        song = self.app.songs_by_id.get(self.song["id"], self.song)
        show = self.app.prefs["show_video"] and self.setup.get("video", True)
        folder = Path(self.app.song_folder(song["id"]))
        f = next((p for p in sorted(folder.glob("video.*")) if p.suffix in (".mp4", ".webm", ".mkv", ".mov")), None)
        self._video = QUrl.fromLocalFile(str(f)).toString() if show and f else ""

    def _count_step(self) -> None:
        if self.state != "count":
            return
        self.count.emit(self._count_n)
        if self._count_meter:
            if self._count_n:
                self._click(0, self._count_n % self._count_meter == 0)
        else:
            self.app.sfx("count" if self._count_n else "go")
        if self._count_n:
            self._count_n -= 1
            self._count_timer.start(self._count_ms)
            return
        self.app.motor.play()
        self._last = time.perf_counter()
        self._set("playing")
        self.syncVideo.emit(self.app.motor.position, True)
        if self._loop_count:  # cuenta de una vuelta: el tema ya se había contado como tocado
            self._loop_count = False
            return
        self.app.api("POST", f"/api/songs/{self.song['id']}/played")

    # ---- cada cuadro ----
    @Slot()
    def frame(self) -> None:
        if self.state not in ("playing", "paused"):
            return
        now = time.perf_counter()
        dt, self._last = min(0.1, now - self._last), now
        m = self.app.motor
        pos = m.position
        t = pos - self.offset
        if t != self._t:
            self._t = t
            self.tChanged.emit()
        self._follow_line(t)
        self._follow_chords(pos)
        if self.state != "playing":
            return
        pr = self.practice
        if pr.looping and pos >= pr.b:
            pr.passes += 1
            self._speed_up()
            m.seek(pr.a)
            pr.reset(pr.a)
            self.app.push_mix()  # pregunta y respuesta: esta vuelta suena o se calla
            self.practiceChanged.emit()
            self._open.clear()
            ch = self.chords
            if ch.bpm and self.app.prefs.get("loop_count_in", True):
                # un compás de cuenta antes de cada vuelta, al tempo del tema: tiempo para volver a la posición
                m.pause()
                self.syncVideo.emit(pr.a, False)
                self._loop_count = True
                self._count_bars()
                self._set("count")
                self._count_step()
                return
            self.syncVideo.emit(pr.a, True)
            return
        if pr.metro or pr.hush:
            pr.eighths = bool(self.app.prefs.get("metronome_eighths"))
            for bt, one in pr.clicks(self.chords.beats, self.chords.down, pos, meter=self.chords.meter):
                self._click(max(0.0, (bt - pos) / max(0.25, m.rate)), one)
        if m.ended or (self.end and pos >= self.end):
            self.finish(True)
            return
        self._judge(t, dt, now)

    def _click(self, at: float, one: bool | None) -> None:
        """Un golpe de metrónomo (el 1 del compás, más agudo; None = corchea, más suave). Suena aunque los sonidos de los menús estén apagados."""
        p = self.app.prefs
        vol = float(p.get("metronome_volume", 0.7))
        ui = max(0.08, float(p["ui_volume"]) * 0.6)
        hi, lo, dur, shape, gain = CLICKS.get(p.get("metronome_sound"), CLICKS["click"])
        gain *= 0.4 if one is None else 1.0
        self.app.motor.k.ke_tone(hi if one else lo, dur, shape, min(4.0, gain * vol / ui), at, 0.0, 0.001)

    # ---- subir la velocidad de a poco ----
    def _prefetch(self) -> None:
        """Deja cargada la velocidad que sigue mientras se repite la actual: el cambio cae justo en la vuelta."""
        want = self.practice.faster(float(self.setup.get("tempo", 1) or 1))
        if want is None or (self._next and self._next[0] == want):
            return
        sid, key = self.song["id"], int(self.setup.get("key", 0))
        self._next = mine = (want, False)
        app = self.app

        def play(folder: Path, stems: list[str], rate: float) -> None:
            if self._next is mine and self.state != "off":
                app.motor.load(folder, app.motor.pick(stems), rate)
                self._next = (want, True)

        def got(v: dict) -> None:
            play(Path(app.song_folder(sid)) / v["dir"], v["stems"], want)

        def failed(_: str) -> None:
            if self._next is mine:
                self._next = None

        if want == 1 and key == 0:
            d = app.files(sid)
            play(Path(d["folder"]) / "stems", d["stems"], 1.0)
        else:
            app.api("POST", f"/api/songs/{sid}/variant", {"key": key, "tempo": want}, got, failed)

    def _speed_up(self) -> None:
        pr, app = self.practice, self.app
        if not pr.train:
            return
        pr.train["laps"] += 1
        want = pr.faster(float(self.setup.get("tempo", 1) or 1))
        if want is None or pr.train["laps"] < pr.train["every"]:
            return
        if not (self._next and self._next == (want, True)):
            self._prefetch()
            return  # todavía se está haciendo: otra vuelta a esta velocidad
        if app.motor.load_state()[0] != 1 or not app.motor.use(keep=True):
            return
        self._next = None
        pr.train["laps"] = 0
        self.setup = {**self.setup, "tempo": want}
        app.loader.key = (self.song["id"], int(self.setup.get("key", 0)), want)
        self.changed.emit()
        app.toast(f"Velocidad: {round(want * 100)} %" + (" · ¡llegaste!" if pr.faster(want) is None else ""))
        self._prefetch()

    @Slot(float, float, int)
    def startTrainer(self, start: float, to: float, every: int) -> None:
        """Repetir la parte desde `start` y subir 5 % cada `every` vueltas hasta `to`."""
        pr = self.practice
        if self.state not in ("playing", "paused") or not self._need_loop():
            return
        pr.passes = 0
        pr.train = {"to": round(to, 2), "step": 0.05, "every": max(1, every), "laps": 0}
        self._reload(tempo=round(start, 2), start=pr.a)

    @Slot()
    def stopTrainer(self) -> None:
        self.practice.train = None
        self._next = None
        self.practiceChanged.emit()

    def _need_loop(self) -> bool:
        """Hay una parte para repetir; si no se marcó ninguna, la parte del tema en la que se está."""
        pr, m = self.practice, self.app.motor
        if not pr.looping:
            span = self.chords.section_span(m.position, m.duration, self.offset)
            if not span:
                self.app.toast("Primero marcá qué parte querés repetir")
                return False
            pr.set_loop(*span)
        return True

    def _reload(self, **more: Any) -> None:
        item, setup = self.item, {**self.setup, **more}
        self._stop_sound()
        self.start({**item, "setup": setup, "again": True})

    # ---- partes guardadas ----
    def _options(self) -> dict:
        return (self.app.songs_by_id.get(self.song.get("id")) or self.song).get("options") or {}

    def _loops(self) -> list[dict]:
        return list(self._options().get("loops") or [])

    def _save_loops(self, loops: list[dict]) -> None:
        def done(song: dict) -> None:
            self.app.upsert(song)
            self.practiceChanged.emit()
        self.app.api("PATCH", f"/api/songs/{self.song['id']}", {"options": {"loops": loops}}, done)

    @Slot(str)
    def saveLoop(self, name: str) -> None:
        pr = self.practice
        if pr.looping:
            name = " ".join(name.split())[:30] or self.chords.section_at(pr.a - self.offset + 0.5) or "Parte"
            loops = [x for x in self._loops() if x["n"] != name] + [{"n": name, "a": round(pr.a, 2), "b": round(pr.b, 2)}]
            self._save_loops(sorted(loops, key=lambda x: x["a"]))
            self.app.toast(f"Guardada: {name}")

    @Slot(int)
    def deleteLoop(self, i: int) -> None:
        loops = self._loops()
        if 0 <= i < len(loops):
            loops.pop(i)
            self._save_loops(loops)

    @Slot(int)
    def useLoop(self, i: int) -> None:
        loops = self._loops()
        if 0 <= i < len(loops) and self.state in ("playing", "paused"):
            pr = self.practice
            pr.set_loop(float(loops[i]["a"]), float(loops[i]["b"]))
            self.app.push_mix()
            self._jump(pr.a)
            self.practiceChanged.emit()

    @Slot(bool)
    def setAsk(self, on: bool) -> None:
        if on and not self._need_loop():
            return
        self.practice.ask = on
        self.practice.passes = 0
        self.app.push_mix()
        self.practiceChanged.emit()

    def _jump(self, to: float) -> None:
        self.app.motor.seek(max(0.0, to))
        self.practice.reset(max(0.0, to))
        self._open.clear()
        self.syncVideo.emit(max(0.0, to), self.state == "playing")

    # ---- corregir acordes y compás ----
    def _raw(self) -> dict:
        return correcciones.read_json(Path(self.app.song_folder(self.song["id"])) / "acordes.json") or {}

    @Slot(result="QVariant")
    def chordHere(self) -> dict:
        """El acorde que suena, separado en nota y tipo como se ve en pantalla, y las correcciones que hay."""
        ch, i = self.chords, self._chord
        ed = correcciones.read_edits(Path(self.app.song_folder(self.song["id"])))
        out = {"ok": False, "meter": ch.meter, "pulse": ed.get("pulse", 1), "edited": bool(ed), "beats": bool(ch.beats),
               "bpm": round(ch.bpm), "names": [teoria.name(k, "", None, ch.flats, ch.latin) for k in range(12)]}
        if not 0 <= i < len(ch.segs) or ch.segs[i]["n"] == "N":
            return out
        r, q, b = teoria.parse(teoria.transpose(ch.segs[i]["n"], ch.shift, ch.flats)) or (0, "", None)
        return {**out, "ok": True, "t": ch.segs[i]["t"], "shown": ch.segs[i]["show"], "root": r, "q": q,
                "bass": -1 if b is None else b}

    def _send_edits(self, ed: dict) -> None:
        self.app.api("PUT", f"/api/songs/{self.song['id']}/chords/edits", ed)

    @Slot(float, int, str, int, bool)
    def editChord(self, t: float, root: int, q: str, bass: int, everywhere: bool) -> None:
        folder, k = Path(self.app.song_folder(self.song["id"])), self.chords.shift
        new = teoria.name(root - k, q, None if bass < 0 else (bass - k) % 12)
        self._send_edits(correcciones.replace(self._raw(), correcciones.read_edits(folder), t, new, everywhere))

    @Slot(str, float)
    def editBeat(self, what: str, v: float) -> None:
        """meter (2 a 7), pulse (0,5 / 1 / 2) o shift (corre el 1 del compás)."""
        ed = correcciones.read_edits(Path(self.app.song_folder(self.song["id"])))
        self._send_edits({**ed, what: ed.get("shift", 0) + int(v) if what == "shift" else int(v) if what == "meter" else v})

    @Slot()
    def editReset(self) -> None:
        self._send_edits({})

    def _follow_chords(self, pos: float) -> None:
        ch = self.chords
        if not ch.beats and not ch.ok:
            return
        i = ch.at(pos) if ch.ok else -1
        sh = ch.sheet_at(pos - self.offset)
        sec = ch.section_at(pos - self.offset)
        if i != self._chord or sh != self._sheet or sec != self._section:
            self._chord, self._sheet, self._section = i, sh, sec
            self.chordChanged.emit()
        b = ch.beat_at(pos)[:2]
        if b != self._beat:
            self._beat = b
            self.beatChanged.emit()

    def _follow_line(self, t: float) -> None:
        i, n = self._line if self._line >= 0 else 0, len(self.lines)
        while i > 0 and self.lines[min(i, n) - 1]["end"] > t:
            i -= 1
        while i < n and self.lines[i]["end"] <= t:
            i += 1
        if i != self._line:
            self._line = i
            self.lineChanged.emit()
            self._line_to_phones(i)
        if self.multi and i < n:
            left = self.lines[i]["start"] - t
            own = tuple(self.own[i])
            if own != self._told and -0.5 < left < 2.2:
                self._told = own
                self._announce(list(own))

    def _announce(self, own: list[int]) -> None:
        joint = len(own) > 1
        p = self.players[own[0]]
        self.turn.emit({"own": own, "joint": joint, "name": p["name"], "avatar": p["avatar"],
                        "color": "#c98a00" if joint else p["color"]})
        self.app.sfx("turn")
        self.app.pads.light(J.JOINT if joint else p["color"])
        for k in own:
            self._to_phone(k, {"turn": True})

    def _judge(self, t: float, dt: float, now: float) -> None:
        perf, pr, mics = self.perf, self.app.prefs, self.app.mics
        if not perf or not self.lanes:
            return
        cache: dict[str, tuple[float | None, float]] = {}
        reads: list[tuple[float | None, float] | None] = []
        for p in self.players:
            if p["nomic"]:
                reads.append(None)
                continue
            src = p["source"]
            if src not in cache:
                cache[src] = mics.read(src)
            kind = parse(src)[0]
            reads.append((cache[src][0], t - LAG[kind] - float(pr["phone_delay" if kind == "phone" else "mic_delay"])))
        fb = perf.step(reads, dt) if self.scoring else [None] * len(reads)
        act = perf.active_at(t)
        for i, lane in enumerate(self.lanes):
            k = next((x for x in lane["players"] if x in act), lane["players"][0])
            note, tt = reads[k]
            ref = perf.ref_at(tt)
            f = fb[k]
            y = -1.0
            if note is not None:
                mid = (self._lo + self._hi) / 2
                y = max(0.0, min(1.0, (J.fold(note, ref if ref is not None else mid) - self._lo) / (self._hi - self._lo)))
            gold = bool(f and f["gold"] and f["q"] == 1)
            self.feed.emit(i, y, (f and f["q"]) or 0.0, k, tt, gold)
            if gold and now - self._gold_t > 0.2:
                self._gold_t = now
                self.app.sfx("gold")
        if pr["autotune"] != "off":
            self.app.motor.k.ke_ref(perf.ref_at(t) or -1)
        if not self.scoring:
            return
        sc = [0 if p["nomic"] else perf.score(k) for k, p in enumerate(self.players)]
        if sc != self._scores:
            self._scores = sc
            self.scoresChanged.emit()
        li = perf.line_at(t)
        if li >= 0:
            self._open.add(li)
        for o in [o for o in self._open if o >= len(self.lines) or t > self.lines[o]["end"] + 0.3]:
            self._open.discard(o)
            for r in perf.close_line(o):
                self._rate(r)

    def _rate(self, r: dict) -> None:
        if not self.app.prefs["line_ratings"]:
            return
        self.rated.emit(r["k"], r["key"], r["label"], r["combo"])
        if r["key"] in ("perfect", "great"):
            self.app.sfx(r["key"])
        if r["key"] == "perfect" and len(self.players) == 1:
            self.app.rumble(0.35, 110)
        self._to_phone(r["k"], {"rating": r["label"], "key": r["key"], "combo": r["combo"],
                                "score": self.perf.score(r["k"])})

    # ---- celulares ----
    def _to_phone(self, k: int, data: dict) -> None:
        kind, pid, _ = parse(self.players[k]["source"])
        if kind == "phone":
            self.app.room.send({"type": "to_mic", "id": pid, "data": data})

    def _notify_phones(self, data: dict) -> None:
        for k, p in enumerate(self.players):
            self._to_phone(k, {**data, "color": p["color"]})

    def _line_to_phones(self, i: int) -> None:
        """Cada celular muestra la línea que viene: la suya bien grande, la de otro apagada."""
        ln = self.lines[i] if 0 <= i < len(self.lines) else None
        for k in range(len(self.players)):
            mine = not self.multi or (ln is not None and k in self.own[i])
            self._to_phone(k, {"line": {"text": ln["text"], "mine": mine, "who": "" if mine else ln["who"]} if ln else None})

    # ---- novedades del tema mientras se canta ----
    def song_changed(self, song: dict) -> None:
        if self.state == "off" or song["id"] != self.song.get("id"):
            return
        if song.get("rev", 0) != self._rev and self.state != "loading":
            self._rev = song.get("rev", 0)
            token = self.item
            self.app.detail(song["id"], lambda d: self._apply(d) if self.item is token and d["lines"] else None, fresh=True)
        if not self._video and self.state in ("playing", "count"):
            self._refresh_video()  # el video terminó de bajar después de empezar
            if self._video:
                self.changed.emit()

    # ---- controles ----
    @Slot(str)
    @Slot(str, float)
    def control(self, action: str, value: float = 0.0) -> None:
        m = self.app.motor
        if self.state not in ("playing", "paused"):
            return
        if action == "toggle":
            action = "pause" if self.state == "playing" else "resume"
        if action == "pause" and self.state == "playing":
            m.pause()
            self._set("paused")
            self.syncVideo.emit(m.position, False)
        elif action == "resume" and self.state == "paused":
            m.play()
            self._last = time.perf_counter()
            self._set("playing")
            self.syncVideo.emit(m.position, True)
        elif action == "seek":
            top = m.available - 2 if self.app.loader.live else m.duration
            m.seek(max(0.0, min(top, m.position + value)))
            self.practice.reset(m.position)
            self._open.clear()
            self.syncVideo.emit(m.position, self.state == "playing")
        elif action == "restart":
            item, setup = self.item, self.setup
            self._stop_sound()
            self.start({**item, "setup": setup, "again": True})
        elif action == "offset":
            self.offset = round(self.offset + value, 2)
            self.changed.emit()
            self._offset_timer.start()
        elif action == "skip":
            self.finish(False)
        elif action == "mark":  # repetir una parte: A, B, soltar
            what = self.practice.mark(self.chords.snap(m.position))
            if what == "off":
                self.practice.set_loop(None, None)
                self.app.push_mix()
            self.app.sfx("toggle")
            self.practiceChanged.emit()
            self.app.toast({"a": "Desde acá… (marcá el final)", "b": "Repitiendo esta parte",
                            "short": "Dejá pasar un poco más y marcá el final",
                            "off": "Ya no se repite"}[what])
        elif action == "loop_section":
            span = self.chords.section_span(m.position, m.duration, self.offset) if not self.practice.looping else None
            self.practice.set_loop(*(span or (None, None)))
            self.app.push_mix()
            self.practiceChanged.emit()
            self.app.sfx("toggle")
            if span:
                self.app.toast(f"Repitiendo {self._section or 'esta parte'}")
                if m.position >= span[1] - 0.2 or m.position < span[0]:
                    m.seek(span[0])
                    self.syncVideo.emit(span[0], self.state == "playing")
        elif action == "loop_clear":
            self.practice.set_loop(None, None)
            self.app.push_mix()
            self.practiceChanged.emit()
        elif action == "metro":
            self.practice.metro = not self.practice.metro
            self.practice.reset(m.position)
            self.practiceChanged.emit()
            if not self.chords.beats:
                self.app.toast("Todavía no se sabe el pulso de este tema")
        elif action == "section":  # ir a la parte anterior o a la siguiente
            starts = sorted({max(0.0, a + self.offset) for a, _ in self.chords.sections} | {0.0})
            if len(starts) < 2:
                starts = self.chords.bars()[::4] or [0.0]
            pos = m.position
            if value > 0:
                to = next((x for x in starts if x > pos + 0.5), None)
            else:
                prev = [x for x in starts if x < pos - 2.0]
                to = prev[-1] if prev else 0.0
            if to is not None:
                self._jump(to - 0.3)
        elif action == "tempo":  # más lento para practicar: se vuelve a cargar desde donde está
            self.practice.train = None  # se eligió a mano: la subida automática termina
            self._reload(tempo=round(value, 2), start=max(0.0, m.position - 1))
        elif action == "stop":
            self.quit()

    def _save_offset(self) -> None:
        if self.song:
            self.app.api("POST", f"/api/songs/{self.song['id']}/offset", {"offset": self.offset}, self.app.upsert)

    def _stop_sound(self) -> None:
        if self._next:
            self.app.motor.k.ke_cancel_load()  # la velocidad que se estaba adelantando ya no va
        self._next = None
        self.practice.passes = 0
        self.app.push_mix()
        self._count_timer.stop()
        self.app.motor.pause()
        self.app.motor.k.ke_ref(-1)

    @Slot()
    def quit(self) -> None:
        """Salir sin terminar."""
        if self.state == "off":
            return
        self._stop_sound()
        self.item = None
        self._set("off")
        self.app.mics.use([])
        self.app.loader.cancel() if self.app.loader.state == "loading" else None
        self.app.room.send({"type": "stop"})
        self.closed.emit()

    def finish(self, natural: bool) -> None:
        if self.state == "off" or self._finishing:
            return
        self._finishing = True
        m, perf = self.app.motor, self.perf
        counted = natural or m.position > m.duration * 0.6
        self._stop_sound()
        res = []
        if perf and self.scoring:
            for o in self._open:
                perf.close_line(o)
            if any(p.hit > 2 for p in perf.p):
                res = [{**p, **perf.stats(k)} for k, p in enumerate(self.players) if not p["nomic"]]
        self._notify_phones({"ev": "end"})
        data = {"results": res, "song": self.song, "setup": self.setup, "mode": self.setup["mode"], "counted": counted,
                "record": max((r["score"] for r in res), default=0) > self.best_before and counted}
        if res and counted:
            self.app.api("POST", "/api/scores", {"song_id": self.song["id"], "mode": self.setup["mode"], "results": [
                {"player_id": r["id"], "score": r["score"], "difficulty": r["difficulty"],
                 "details": {k: r[k] for k in ("accuracy", "perfect", "combo", "golden", "stars")}} for r in res]},
                lambda _: self.app.refresh_songs())
        self.item = None
        self._set("off")
        self.app.mics.use([])
        self.app.room.send({"type": "stop"})
        self.finished.emit(data)
