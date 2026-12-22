"""El estado de la app: catálogo, jugadores, sala, ajustes, micrófonos y preparación del tema. La pantalla (QML) solo
muestra lo que hay acá y llama a estas funciones."""
from __future__ import annotations

import json
import logging
import random
import re
import subprocess
import sys
import time
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import (Property, QAbstractListModel, QModelIndex, QObject, QSortFilterProxyModel, Qt, QTimer, QUrl,
                            Signal, Slot)
from PySide6.QtQml import QJSValue

from .. import __version__, correcciones, teoria
from ..config import OUT, Settings, out_root
from ..prefs import DEFAULTS, machine_defaults
from . import juego as J
from .enlace import Api, Room
from .escenario import Loader, Stage
from .mandos import Pads
from .microfonos import Mics, parse
from .motor import Motor
from .musico import INSTRUMENTS, Chords, lyric_sections, practice_mix
from .novedades import News
from .tomas import Take

log = logging.getLogger("karaoke.app")
STATUS = {"queued": "En cola", "downloading": "Bajando", "separating": "Separando", "lyrics": "Letra", "pitch": "Notas",
          "ready": "Lista", "error": "Error"}


def plain(s: str) -> str:
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if not unicodedata.combining(c))


def fmt_time(s: float) -> str:
    s = max(0, int(s or 0))
    return f"{s // 60}:{s % 60:02d}"


def scrub(text: str) -> str:
    """Saca lo personal de un texto para compartir: carpetas del usuario, correos y direcciones de la red de la casa."""
    for sep in ("\\", "/", "\\\\"):
        home = str(Path.home()).replace("\\", sep)
        text = re.sub(re.escape(home), "~", text, flags=re.I)
    text = re.sub(r"(?i)\b[a-z]:(\\+|/)[^\s'\",)]+", "<carpeta>", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<correo>", text)
    text = re.sub(r"\b(?!127\.)\d{1,3}(\.\d{1,3}){3}\b", "<ip>", text)
    user = Path.home().name
    return re.sub(rf"\b{re.escape(user)}\b", "<usuario>", text, flags=re.I) if len(user) > 2 else text


def unwrap(v: Any) -> Any:
    return v.toVariant() if isinstance(v, QJSValue) else v


class SongModel(QAbstractListModel):
    """Las canciones. Cada cambio toca solo su tarjeta: la lista no se redibuja entera."""

    ROLES = ["sid", "title", "artist", "cover", "status", "stage", "progress", "favorite", "duet", "best", "bestName",
             "ready", "refining", "duration", "source", "error", "plays", "language", "key", "chords", "bpm", "songKey",
             "genre", "state", "practice"]

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.ids: list[int] = []

    def roleNames(self) -> dict[int, bytes]:
        return {Qt.UserRole + i: r.encode() for i, r in enumerate(self.ROLES)}

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.ids)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid() or role < Qt.UserRole:
            return None
        return self.app.cached_view(self.ids[index.row()])[self.ROLES[role - Qt.UserRole]]

    def reset(self) -> None:
        self.beginResetModel()
        self.ids = sorted(self.app.songs_by_id)
        self.endResetModel()

    def upsert(self, sid: int) -> None:
        if sid in self.ids:
            i = self.index(self.ids.index(sid))
            self.dataChanged.emit(i, i)
        else:
            n = len(self.ids)
            self.beginInsertRows(QModelIndex(), n, n)
            self.ids.append(sid)
            self.endInsertRows()

    def drop(self, sid: int) -> None:
        if sid in self.ids:
            r = self.ids.index(sid)
            self.beginRemoveRows(QModelIndex(), r, r)
            self.ids.pop(r)
            self.endRemoveRows()


def on_the_way(s: dict) -> bool:
    """Todavía se prepara (o falló), aunque ya se pueda cantar."""
    return s["status"] != "ready" or not s.get("done", 1)


class SongView(QSortFilterProxyModel):
    """Lo que se ve: filtro + artista + orden + búsqueda (en título, artista y tonalidad), con las listas primero.

    El texto de búsqueda de cada tema se arma una sola vez: buscar entre cientos de temas no traba la pantalla."""

    countChanged = Signal()
    artistsChanged = Signal()
    SORTS = {"artist": "Artista", "title": "Título", "new": "Recientes", "top": "Más tocadas", "length": "Duración"}

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.mode, self.words, self.artist, self.order, self.genre = "all", [], "", "artist", ""
        self._hay: dict[int, str] = {}
        self.setSourceModel(app.model)
        self.setDynamicSortFilter(True)
        self.sort(0)
        for s in (self.rowsInserted, self.rowsRemoved, self.modelReset, self.layoutChanged):
            s.connect(self.countChanged)
        app.model.modelReset.connect(self._forget)

    count = Property(int, lambda s: s.rowCount(), notify=countChanged)
    filterName = Property(str, lambda s: s.mode, notify=countChanged)
    artistName = Property(str, lambda s: s.artist, notify=countChanged)
    orderName = Property(str, lambda s: s.order, notify=countChanged)
    genreName = Property(str, lambda s: s.genre, notify=countChanged)

    @Property("QVariant", notify=artistsChanged)
    def genres(self) -> list[dict]:
        """Los géneros que hay en el catálogo, con cuántos temas tiene cada uno (los más grandes primero)."""
        n: dict[str, int] = {}
        for x in self.app.songs_by_id.values():
            g = x.get("genre") or "Otros"
            n[g] = n.get(g, 0) + 1
        todos = [{"v": "", "t": "Todos", "n": len(self.app.songs_by_id)}]
        if len(n) < 2:  # un solo género: «Todos 16 · Otros 16» repetía lo mismo
            return todos
        return todos + [
            {"v": g, "t": g, "n": c} for g, c in sorted(n.items(), key=lambda kv: (kv[0] == "Otros", -kv[1], kv[0]))]
    sorts = Property("QVariant", lambda s: [{"v": k, "t": v} for k, v in s.SORTS.items()], constant=True)

    @Property("QVariant", notify=artistsChanged)
    def artists(self) -> list[dict]:
        seen: dict[str, list] = {}
        for x in self.app.songs_by_id.values():
            a = (x.get("artist") or "").strip()
            if a:
                k = plain(a)
                seen.setdefault(k, [a, 0])[1] += 1
        return [{"v": "", "t": "Todos los artistas"}] + [{"v": k, "t": f"{v[0]} ({v[1]})"}
                                                         for k, v in sorted(seen.items())]

    def _forget(self) -> None:
        self._hay.clear()
        self.artistsChanged.emit()

    def touched(self, sid: int) -> None:
        self._hay.pop(sid, None)  # la lista de artistas y géneros se rearma solo si cambian (App.upsert)

    def song(self, row: int) -> dict:
        return self.app.songs_by_id[self.app.model.ids[row]]

    def hay(self, s: dict) -> str:
        h = self._hay.get(s["id"])
        if h is None:
            h = self._hay[s["id"]] = plain(f"{s['title']} {s['artist']} {s['track']} {s.get('song_key') or ''} "
                                           f"{s.get('genre') or ''}")
        return h

    def filterAcceptsRow(self, row: int, parent: QModelIndex) -> bool:
        s = self.song(row)
        m = self.mode
        if (m == "fav" and not s["favorite"]) or (m == "duet" and not s["duet"]) \
                or (m == "chords" and s.get("chords") not in ("web", "audio")) \
                or (m == "learn" and (s.get("options") or {}).get("state") not in ("aprendiendo", "casi")) \
                or (m == "web" and s.get("chords") != "web") or (m == "wip" and not on_the_way(s)):
            return False
        if self.artist and plain(s.get("artist") or "").strip() != self.artist:
            return False
        if self.genre and (s.get("genre") or "Otros") != self.genre:
            return False
        if not self.words:
            return True
        hay = self.hay(s)
        return all(w in hay for w in self.words)

    def lessThan(self, a: QModelIndex, b: QModelIndex) -> bool:
        return self._key(self.song(a.row())) < self._key(self.song(b.row()))

    def _key(self, s: dict) -> tuple:
        name = plain(f"{s['artist']} {s['track'] or s['title']}")
        o = self.order
        if self.mode in ("new", "top"):
            o = self.mode
        first = {"new": -s["created_at"], "top": -s["play_count"], "length": s.get("duration") or 0,
                 "title": plain(s["track"] or s["title"])}.get(o, -s["favorite"])
        return (0 if s["status"] == "ready" else 1, first, name, s["id"])

    @Slot(str, str)
    def show(self, mode: str, text: str) -> None:
        self.beginFilterChange()
        order, self.mode, self.words = (self.mode, mode), mode, plain(text).split()
        # buscar no cambia el orden: solo se vuelve a filtrar (con cientos de temas, ordenar por cada letra traba)
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        if order[0] != mode and {"new", "top"} & set(order):
            self.invalidate()
        self.countChanged.emit()

    @Slot(str)
    def setArtist(self, a: str) -> None:
        self.beginFilterChange()
        self.artist = a
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        self.countChanged.emit()

    @Slot(str)
    def setGenre(self, g: str) -> None:
        self.beginFilterChange()
        self.genre = g
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        self.countChanged.emit()

    @Slot(str)
    def setOrder(self, o: str) -> None:
        self.order = o if o in self.SORTS else "artist"
        self.invalidate()
        self.countChanged.emit()

    @Slot(int, result=int)
    def idAt(self, row: int) -> int:
        i = self.mapToSource(self.index(row, 0))
        return self.app.model.ids[i.row()] if i.isValid() else -1

    @Slot(int, result=int)
    def rowOf(self, sid: int) -> int:
        if sid not in self.app.model.ids:
            return -1
        return self.mapFromSource(self.app.model.index(self.app.model.ids.index(sid))).row()


class Lobby(QObject):
    """Preparar un tema: modo, quiénes cantan, con qué micrófono, tono, velocidad, mezcla..."""

    changed = Signal()
    levels = Signal("QVariant")
    goChanged = Signal()

    def __init__(self, app: "App"):
        super().__init__(app)
        self.app = app
        self.song: dict = {}
        self.d: dict | None = None
        self.slots: list[dict] = []
        self.opts: dict[str, Any] = {}
        self.ready, self.p, self.msg = False, 0.0, ""
        self._fit: tuple | None = None  # el tono que le queda cómodo a quien canta: (tema, jugador, tono)
        self._save = QTimer(self)
        self._save.setSingleShot(True)
        self._save.setInterval(500)
        self._save.timeout.connect(self._save_opts)
        self._meter = QTimer(self)
        self._meter.setInterval(50)
        self._meter.timeout.connect(self._levels)
        app.loader.progress.connect(self._progress)
        app.mics.changed.connect(self._mics_changed)

    songInfo = Property("QVariant", lambda s: s.app.view(s.song) if s.song else {}, notify=changed)
    slotList = Property("QVariant", lambda s: s._slot_view(), notify=changed)
    options = Property("QVariant", lambda s: s.opts, notify=changed)
    nomic = Property(bool, lambda s: s.app.local.get("nomic", False), notify=changed)
    isReady = Property(bool, lambda s: s.ready, notify=goChanged)
    progress = Property(float, lambda s: s.p, notify=goChanged)
    message = Property(str, lambda s: s.msg, notify=goChanged)
    startChoices = Property("QVariant", lambda s: s._starts(), notify=changed)
    hasBacking = Property(bool, lambda s: bool(s.d and "lead" in s.d["info"]["stems"]), notify=changed)
    hasDuet = Property(bool, lambda s: bool(s.d and s.d["duet"]), notify=changed)
    warnings = Property("QVariant", lambda s: s._warn(), notify=changed)
    instrument = Property(str, lambda s: s.opts.get("instrument", "voz"), notify=changed)
    practicing = Property(bool, lambda s: s.opts.get("instrument", "voz") != "voz", notify=changed)
    chordInfo = Property("QVariant", lambda s: s._chord_preview(), notify=changed)
    stemMix = Property("QVariant", lambda s: s._mix(), notify=changed)
    fitKey = Property("QVariant", lambda s: s._suggest(), notify=changed)
    micChoices = Property("QVariant", lambda s: s._mic_choices(), notify=changed)
    history = Property("QVariant", lambda s: s._history(), notify=changed)
    takeMic = Property(str, lambda s: s.app.local.get("take_mic", ""), notify=changed)

    # ---- abrir / cerrar ----
    @Slot(int)
    def open(self, sid: int) -> None:
        app = self.app
        self.song = app.songs_by_id.get(sid) or {}
        if not self.song:
            return
        self.d, self.ready = None, False
        o = self.song.get("options") or {}
        inst = app.local.get("instrument") or app.prefs.get("instrument", "voz")
        if app.local.get("app_mode", "karaoke") == "karaoke":
            inst = "voz"  # en modo karaoke no hay instrumentos: se canta
        self.opts = {"key": o.get("key", 0), "cents": o.get("cents", 0), "tempo": o.get("tempo", 1.0), "preset": o.get("preset", "karaoke"),
                     "guide": o.get("guide", app.prefs["guide_default"]), "start": o.get("start", 0), "split": "auto",
                     "relay": "stanza", "video": o.get("video", True),
                     "instrument": inst if inst in INSTRUMENTS else "voz", "capo": int(o.get("capo", 0)),
                     "metronome": bool(app.local.get("metronome", False)), "notes": o.get("notes") or "",
                     "state": o.get("state") or ""}
        self._recall()
        app.mics.refresh()
        self._fill()
        self._recall_singer()
        app.detail(sid, self._got, fresh=True)
        if not self.song.get("chords") and self.song.get("status") == "ready" and self.song.get("done", 1) \
                and app.local.get("app_mode", "karaoke") == "ensayo":
            app.api("POST", f"/api/songs/{sid}/chords", {"urgent": True}, lambda _: None, lambda _: None)
        self._use()
        self._meter.start()
        self.prepare()
        self.changed.emit()

    @Slot()
    def close(self) -> None:
        self._meter.stop()
        if self._save.isActive():
            self._save.stop()
            self._save_opts()
        if self.app.stage.state == "off":
            self.app.mics.use([])

    def _got(self, d: dict) -> None:
        self.d = d
        self.changed.emit()

    @property
    def rehearsing(self) -> bool:
        return self.app.local.get("app_mode", "karaoke") == "ensayo"

    def _recall(self) -> None:
        """En Ensayo cada instrumento recuerda cómo dejó este tema (tono, velocidad, cejilla, desde dónde, metrónomo);
        la primera vez arranca como suele ensayar ese músico (la batería, con metrónomo)."""
        if not self.rehearsing:
            return
        inst = self.opts.get("instrument", "voz")
        o = self._saved()
        mem = (o.get("ensayo") or {}).get(inst)
        self.opts.update(key=o.get("key", 0), cents=o.get("cents", 0), tempo=o.get("tempo", 1.0), start=o.get("start", 0),
                         capo=int(o.get("capo", 0)), metronome=bool(INSTRUMENTS.get(inst, {}).get("metro", False)))
        self.opts.update({k: mem[k] for k in ENSAYO if k in mem} if mem else {})

    def _saved(self) -> dict:
        """Lo que el tema tiene guardado ahora (self.song puede ser de antes del último cambio)."""
        return (self.app.songs_by_id.get(self.song.get("id")) or self.song).get("options") or {}

    @property
    def singer(self) -> int | None:
        """Quien canta solo en Karaoke: el tono se recuerda para esa persona, no para todos."""
        return self.slots[0]["player_id"] if self.app.mode == "solo" and self.slots and not self.rehearsing else None

    def _recall_singer(self) -> None:
        if not self.rehearsing:
            self.opts["key"] = self.app.tone_for(self.singer, self.song)

    def _suggest(self) -> dict:
        """El tono más cómodo para quien canta, según las notas que cantó otras veces."""
        p = self.app.player(self.slots[0]["player_id"]) if self.slots and self.app.mode == "solo" else None
        if not p or not self.d or not self.d.get("pitch") or not p.get("lo") or not p.get("hi") or self.practicing_now:
            return {}
        now = (self.song["id"], p["id"], p["lo"], p["hi"], self.song.get("rev"))
        if not self._fit or self._fit[0] != now:
            self._fit = (now, J.best_key(self.d["pitch"], float(p["lo"]), float(p["hi"])))
        k = self._fit[1]
        return {} if k is None or k == int(self.opts.get("key", 0)) else {"key": k, "who": p["name"]}

    @property
    def practicing_now(self) -> bool:
        return self.opts.get("instrument", "voz") != "voz"

    def _mic_choices(self) -> list[dict]:
        """Con qué grabarse ensayando un instrumento (nada = no se abre ningún micrófono)."""
        return [{"v": "", "t": "No"}] + [{"v": x["key"], "t": x["label"]} for x in self.app.mics.sources() if x["key"] != "none"]

    def _history(self) -> dict:
        s = self.app.songs_by_id.get(self.song.get("id")) or self.song
        secs = float(s.get("practice_s") or 0)
        if secs < 60:
            return {}
        return {"minutes": round(secs / 60), "text": f"{spell_time(secs)} de ensayo" + (
            f" · última vez {ago(s['practice_last'])}" if s.get("practice_last") else "")}

    def sync(self, what: dict) -> None:
        """Lo que se cambió con el tema sonando (tono, velocidad, metrónomo) queda acá y se guarda."""
        self.opts.update(what)
        self._save.start()
        self.changed.emit()

    def _fill(self) -> None:
        app, mode = self.app, self.app.mode
        saved = (app.local.get("slots") or {}).get(mode) or []
        m = J.MODES[mode]
        self.slots = []
        for k in range(max(m["min"], min(m["max"], len(saved) or m["min"]))):
            sv = saved[k] if k < len(saved) else {}
            self._add(sv)

    def _add(self, sv: dict | None = None) -> None:
        sv, app = sv or {}, self.app
        taken = {s["player_id"] for s in self.slots}
        pid = sv.get("player_id")
        if not app.player(pid) or pid in taken:
            pid = next((p["id"] for p in app.players if p["id"] not in taken), None)
        src = sv.get("source")
        if app.local.get("nomic") or not src or src == "none" or not app.mics.has(src):
            src = self.default_source(pid, len(self.slots))
        self.slots.append({"player_id": pid, "source": src, "difficulty": sv.get("difficulty") or app.prefs["difficulty"]})

    def default_source(self, pid: int | None, k: int) -> str:
        app = self.app
        if app.local.get("nomic"):
            return "none"
        srcs = app.mics.sources()
        phone = next((s["key"] for s in srcs if s["kind"] == "phone" and s.get("player_id") == pid and pid), None)
        if phone:
            return phone
        mine = app.local.get("src", {}).get(str(pid))
        if mine and mine != "none" and app.mics.has(mine):
            return mine
        return app.mics.default()

    def setup_for(self, item: dict) -> dict:
        """Un tema de la cola o del celular no trae preparación: se arma con lo que se recuerda."""
        app = self.app
        app.mics.refresh()
        o = item["song"].get("options") or {}
        mem = (app.local.get("slots") or {}).get(item["mode"]) or []
        slots = [{"player_id": pid, "source": self.default_source(pid, k),
                  "difficulty": (mem[k] if k < len(mem) else {}).get("difficulty") or app.prefs["difficulty"]}
                 for k, pid in enumerate(item.get("players") or [None])]
        one = slots[0]["player_id"] if item["mode"] == "solo" else None
        mine = item.get("from_list") or {}  # viene de una lista: manda el tono y la velocidad que tiene ahí

        def pick(k: str, own: Any) -> Any:
            return own if mine.get(k) is None else mine[k]

        inst = app.local.get("instrument") or app.prefs.get("instrument", "voz")
        if mine and self.rehearsing and inst != "voz":  # el repertorio de un ensayo se toca con el instrumento de uno
            o = {**o, "metronome": bool(INSTRUMENTS.get(inst, {}).get("metro", False)), **((o.get("ensayo") or {}).get(inst) or {})}
            mic = app.local.get("take_mic", "")
            return {"mode": "solo", "slots": [{**s, "source": "none"} for s in slots[:1]], "key": pick("key", o.get("key", 0)), "cents": o.get("cents", 0),
                    "tempo": pick("tempo", o.get("tempo", 1.0)), "start": o.get("start", 0), "preset": "karaoke",
                    "guide": o.get("guide", app.prefs["guide_default"]), "split": "auto", "relay": "stanza",
                    "video": o.get("video", True), "instrument": inst, "capo": int(o.get("capo", 0)),
                    "metronome": bool(o.get("metronome")), **({"mic": mic} if mic and app.mics.has(mic) else {})}
        return {"mode": item["mode"], "slots": slots, "key": pick("key", app.tone_for(one, item["song"])),
                "cents": o.get("cents", 0), "tempo": pick("tempo", o.get("tempo", 1.0)),
                "start": o.get("start", 0), "preset": o.get("preset", "karaoke"),
                "guide": o.get("guide", app.prefs["guide_default"]), "split": "auto", "relay": "stanza",
                "video": o.get("video", True), "instrument": "voz", "capo": int(o.get("capo", 0))}

    # ---- lo que se ve ----
    def _slot_view(self) -> list[dict]:
        app = self.app
        parts = self._parts()
        srcs = app.mics.sources()
        out = []
        for k, s in enumerate(self.slots):
            p = app.player(s["player_id"])
            opts = [{"v": x["key"], "t": x["label"]} for x in srcs]
            if not any(x["v"] == s["source"] for x in opts):
                opts.insert(0, {"v": s["source"], "t": "Desconectado"})
            out.append({"name": p["name"] if p else "Invitado", "avatar": p["avatar"] if p else "👤",
                        "color": J.SLOT_COLORS[k], "source": s["source"], "sources": opts, "difficulty": s["difficulty"],
                        "part": parts[k] if k < len(parts) else "", "kind": parse(s["source"])[0],
                        "canRemove": len(self.slots) > J.MODES[app.mode]["min"]})
        return out

    def _owners(self) -> list[list[int]]:
        ln, o = self.d["lines"], self.opts
        saved = [x.get("part") or "a" for x in ln] if o["split"] == "auto" and self.d["duet"] else None
        return J.owners(ln, self.app.mode, len(self.slots), saved, o["relay"], self.d["pitch"],
                        "stanza" if o["split"] == "auto" else o["split"])

    def _parts(self) -> list[str]:
        if not self.d or self.app.mode not in ("duo", "relay"):
            return []
        own = self._owners()
        joint = sum(len(o) > 1 for o in own)
        return [f"{sum(o == [k] for o in own)} líneas" + (f" + {joint} juntos" if joint and self.app.mode == "duo" else "")
                for k in range(len(self.slots))]

    def _starts(self) -> list[dict]:
        out = [{"v": 0, "t": "Desde el principio"}]
        if self.d and self.d["lines"]:
            first = self.d["lines"][0]["start"]
            if first > 8:
                out.append({"v": int(first - 3), "t": f"Saltar la intro ({fmt_time(first - 3)})"})
            ch = self.d["chorus"]
            if ch and ch > 20:
                out.append({"v": int(ch - 2), "t": f"Desde el estribillo ({fmt_time(ch - 2)})"})
        cur = self.opts.get("start", 0)
        if cur and not any(x["v"] == cur for x in out):
            out.append({"v": cur, "t": f"Desde {fmt_time(cur)}"})
        return out

    def _mix(self) -> dict:
        """La mezcla para ensayar con este instrumento (la última que se usó, o la de fábrica)."""
        inst = self.opts.get("instrument", "voz")
        saved = (self.app.local.get("mixes") or {}).get(inst)
        return {**practice_mix(inst, float(self.opts.get("guide", 0.15))), **(saved or {})}

    @Slot(str, float)
    def setStem(self, name: str, v: float) -> None:
        inst = self.opts.get("instrument", "voz")
        self.app.local.setdefault("mixes", {}).setdefault(inst, {})[name] = round(v, 3)
        self.app.save_local()
        self.changed.emit()

    @Slot()
    def resetStems(self) -> None:
        (self.app.local.get("mixes") or {}).pop(self.opts.get("instrument", "voz"), None)
        self.app.save_local()
        self.changed.emit()

    def _chord_preview(self) -> dict:
        if not self.d:
            return {"ok": False, "state": "loading"}
        data = self.d.get("acordes")
        st = self.song.get("chords") or ""
        if not data:
            return {"ok": False, "state": "none" if st == "none" else "busy" if self.song.get("status") == "ready"
                    else "wait"}
        ch = Chords(data, int(self.opts.get("key", 0)), int(self.opts.get("capo", 0)),
                    self.app.prefs.get("chord_names") == "latin")
        v = ch.view()
        names = [s["n"] for s in ch.segs if s["n"] != "N"]
        return {"ok": ch.ok, "state": "ok", "key": v["key"], "bpm": v["bpm"], "shapes": list(v["shapes"].values())[:8],
                "source": v["source"], "suggestedCapo": int((data.get("sheet") or {}).get("capo") or 0),
                "easyCapo": teoria.easy_capo(names, ch.shift),
                "count": len(v["shapes"]), "cents": ch.cents, "scale": v["scale"]}

    def _warn(self) -> list[str]:
        app, out = self.app, []
        if self.opts.get("instrument", "voz") != "voz":
            return out
        nomic = app.local.get("nomic", False)
        used = [s["source"] for s in self.slots if s["source"] != "none"]
        if app.mode == "versus":
            if nomic:
                out.append("Sin micrófono no hay puntaje: la batalla la decide la gente.")
            elif len(set(used)) < len(used):
                out.append("Dos jugadores comparten micrófono y van a sacar lo mismo. Sumá otro micrófono o usá un celular.")
        if app.mode == "relay" and not nomic and len(set(used)) == 1 and len(used) > 1:
            out.append("Se pasan el micrófono: la pantalla avisa a quién le toca.")
        if not nomic and any(not app.mics.has(s) for s in used):
            out.append("Hay un micrófono que no está conectado.")
        if not nomic and app.mics.error:
            out.append(app.mics.error)
        return out

    def _levels(self) -> None:
        out = []
        for s in self.slots:
            note, lv = self.app.mics.read(s["source"])
            out.append({"level": min(1.0, (lv or 0) ** 0.5 * 2.3), "note": J_NOTES[round(note) % 12] if note else ""})
        self.levels.emit(out)

    def _mics_changed(self) -> None:
        """Alguien abrió (o cerró) su celular como micrófono: se le asigna solo."""
        if not self._meter.isActive():
            return
        app = self.app
        if not app.local.get("nomic"):
            for s in self.slots:
                phone = next((p for p in app.mics.phones.values() if p["player_id"] == s["player_id"]), None)
                if phone and s["source"] != f"phone:{phone['id']}" and parse(s["source"])[0] != "phone":
                    s["source"] = f"phone:{phone['id']}"
                    app.toast(f"{phone['name']} canta con su celular")
                elif parse(s["source"])[0] == "phone" and not app.mics.has(s["source"]):
                    s["source"] = self.default_source(s["player_id"], 0)
        self._use()
        self.changed.emit()

    def _use(self) -> None:
        if self.practicing_now:  # ensayando no se abre ningún micrófono (salvo el que se eligió para grabarse)
            mic = self.app.local.get("take_mic", "")
            self.app.mics.use([mic] if mic and self.app.mics.has(mic) else [])
            self.app.apply_voice()
            return
        self.app.mics.use([s["source"] for s in self.slots])
        self.app.apply_voice()

    # ---- cambios ----
    @Slot(str)
    def setMode(self, mode: str) -> None:
        if mode == self.app.mode:
            return
        self._remember()
        self.app.set_mode(mode)
        m = J.MODES[mode]
        saved = (self.app.local.get("slots") or {}).get(mode) or []
        while len(self.slots) < m["min"]:
            self._add(saved[len(self.slots)] if len(self.slots) < len(saved) else None)
        del self.slots[m["max"]:]
        self._touched()

    @Slot(int, int)
    def setPlayer(self, k: int, pid: int) -> None:  # 0 = invitado
        new = pid or None
        for j, s in enumerate(self.slots):
            if j != k and new and s["player_id"] == new:
                s["player_id"] = self.slots[k]["player_id"]  # intercambian
        self.slots[k]["player_id"] = new
        self.slots[k]["source"] = self.default_source(new, k)
        self._recall_singer()
        self._touched()

    @Slot(int, str, str)
    def setSlot(self, k: int, what: str, value: str) -> None:
        self.slots[k][what] = value
        self._touched()

    @Slot()
    def addSlot(self) -> None:
        if len(self.slots) < J.MODES[self.app.mode]["max"]:
            self._add()
            self._touched()

    @Slot(int)
    def removeSlot(self, k: int) -> None:
        if len(self.slots) > J.MODES[self.app.mode]["min"]:
            self.slots.pop(k)
            self._touched()

    @Slot(bool)
    def setNomic(self, on: bool) -> None:
        self.app.local["nomic"] = on
        for k, s in enumerate(self.slots):
            s["source"] = self.default_source(s["player_id"], k)
        self._touched()

    def _touched(self) -> None:
        self._remember()
        self._use()
        self.changed.emit()

    def _remember(self) -> None:
        loc = self.app.local
        loc["slots"] = {**(loc.get("slots") or {}), self.app.mode: [dict(s) for s in self.slots]}
        for s in self.slots:
            if s["player_id"] and s["source"] != "none":
                loc.setdefault("src", {})[str(s["player_id"])] = s["source"]
        self.app.save_local()

    @Slot(str, "QVariant")
    def setOption(self, k: str, v: Any) -> None:
        v = unwrap(v)
        if self.opts.get(k) == v:
            return
        if k == "mic":
            self.app.local["take_mic"] = v
            self.app.save_local()
            self._use()
            self.changed.emit()
            return
        if k == "instrument" and self._save.isActive():  # lo que se tocó recién es del instrumento de antes
            self._save.stop()
            self._save_opts()
        self.opts[k] = v
        if k == "instrument":
            self.app.local["instrument"] = v
            self.app.save_local()
            if v != "voz" and self.app.mode != "solo":
                self.setMode("solo")
            self._recall()  # lo que este instrumento tenía en este tema
            self._use()
        elif k == "metronome":
            self.app.local["metronome"] = v
            self.app.save_local()
        if k not in ("split", "relay", "instrument") and (k != "metronome" or self.rehearsing):
            self._save.start()
        self.changed.emit()

    def _save_opts(self) -> None:
        o = self.opts
        if self.rehearsing:  # en Ensayo se guarda aparte por instrumento: no le cambia el tono al karaoke
            mem = {**(self._saved().get("ensayo") or {}), o.get("instrument", "voz"): {k: o[k] for k in ENSAYO}}
            out = {"ensayo": mem, **{k: o[k] for k in ("notes", "state", "preset", "guide", "video")}}
            sid = self.song["id"]
            if sid in self.app.songs_by_id:  # sin esperar la respuesta: cambiar de instrumento enseguida no pierde nada
                self.app.songs_by_id[sid] = {**self.app.songs_by_id[sid], "options": {**self._saved(), **out}}
        else:
            out = {k: o[k] for k in ("key", "cents", "tempo", "preset", "guide", "start", "video", "capo")}
            if self.singer:
                self.app.keep_tone(self.singer, self.song["id"], out.pop("key"))
        self.app.api("PATCH", f"/api/songs/{self.song['id']}", {"options": out}, self.app.upsert)

    # ---- cargar mientras se eligen jugadores: al tocar "cantar" arranca al instante ----
    def prepare(self) -> None:
        self.ready = False
        self.goChanged.emit()
        sid = self.song["id"]

        def done(err: str) -> None:
            if self.song.get("id") != sid or err == "cancelado":
                return
            self.ready, self.msg = not err, err
            self.goChanged.emit()

        self.app.take.stop_play()
        self.app.loader.load(self.song, done)

    def _progress(self, p: float, msg: str) -> None:
        self.p = p
        if msg:
            self.msg = msg
        self.goChanged.emit()

    @Slot(result=bool)
    def sing(self) -> bool:
        if not self.song:
            return False
        self._remember()
        o = self.opts
        inst = o.get("instrument", "voz")
        slots = [dict(s) for s in self.slots]
        if inst != "voz":
            slots = [{**slots[0], "source": "none"}]
        setup = {"mode": self.app.mode if inst == "voz" else "solo", "slots": slots,
                 **{k: o[k] for k in ("key", "cents", "tempo", "start", "preset", "guide", "split", "relay", "video",
                                      "instrument", "capo", "metronome")}}
        if inst != "voz":
            if o["preset"] == "karaoke":
                setup["mix"] = self._mix()
            mic = self.app.local.get("take_mic", "")
            if mic and self.app.mics.has(mic):
                setup["mic"] = mic
        self.app.room.send({"type": "play_now", "song_id": self.song["id"], "mode": self.app.mode, "setup": setup,
                            "players": [s["player_id"] for s in self.slots if s["player_id"]]})
        return True


ENSAYO = ("key", "cents", "tempo", "start", "capo", "metronome")  # lo que cada instrumento recuerda de cada tema


def spell_time(s: float) -> str:
    m = round(s / 60)
    return f"{m} min" if m < 60 else f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "")


def ago(day: str) -> str:
    try:
        n = (date.today() - date.fromisoformat(day)).days
    except ValueError:
        return ""
    return "hoy" if n <= 0 else "ayer" if n == 1 else f"hace {n} días" if n < 14 else f"hace {n // 7} semanas" if n < 60 \
        else f"hace {n // 30} meses"


J_NOTES = ["Do", "Do#", "Re", "Re#", "Mi", "Fa", "Fa#", "Sol", "Sol#", "La", "La#", "Si"]


class App(QObject):
    prefsChanged = Signal()
    playersChanged = Signal()
    roomChanged = Signal()
    listsChanged = Signal()
    tunerChanged = Signal()
    infoChanged = Signal()
    modeChanged = Signal()
    onlineChanged = Signal()
    padChanged = Signal()
    devicesChanged = Signal()
    busyChanged = Signal()
    soundChanged = Signal()
    action = Signal(str)  # flechas, A, B... del mando
    toasted = Signal(str)
    songReady = Signal(int)
    appModeChanged = Signal()
    wipChanged = Signal()
    upNext = Signal("QVariant")  # el tema de la cola que arranca solo en unos segundos (None = se canceló)

    def __init__(self, s: Settings, port: int, parent: QObject | None = None):
        super().__init__(parent)
        self.s = s
        self.local_path = s.data_dir / "pantalla.json"  # lo que recuerda esta pantalla: micrófonos, jugadores, salida
        try:
            self.local: dict[str, Any] = json.loads(self.local_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.local = {}
        self.prefs: dict[str, Any] = dict(DEFAULTS)
        self.players: list[dict] = []
        self.songs_by_id: dict[int, dict] = {}
        self.room_state: dict[str, Any] = {"queue": [], "now": None, "options": {}, "ranking": [], "recent": [], "mics": []}
        self.info: dict[str, Any] = {"version": __version__}
        self.mode = self.local.get("mode", "solo")
        self.mix: dict[str, Any] = {**J.preset_mix("karaoke"), "master": 1.0, "preset": "karaoke"}
        self._mix_out: dict[str, Any] = {}
        self._details: dict[int, dict] = {}
        self._views: dict[int, dict] = {}
        self._first_room = True
        self._pad = ("", 0)
        self._wip = 0
        self.daw: dict[str, Any] = {}  # la exportación de pistas en curso: {sid, p, text, folder}
        self.proc: dict[str, Any] = {"order": [], "held": [], "hold_all": False, "current": None, "step": "", "waits": {}}
        self.sound_ok = False
        self._last_saved: dict[str, str] = {}  # lo último que se guardó de cada cosa
        self.open_files = True  # abrir lo que se guarda con el programa de la PC (las pruebas lo apagan)

        self.motor = Motor()
        self.api = Api(port, self)
        self.api.on_error = self._api_error
        self.room = Room(port, self)
        self.mics = Mics(self.motor, self)
        self.pads = Pads(self)
        self.loader = Loader(self)
        self.model = SongModel(self)
        self.view_model = SongView(self)
        self.stage = Stage(self)
        self.lobby = Lobby(self)
        self.news = News(self)
        self.take = Take(self)
        self._dialogs, self._boot, self._resume, self._next_at = False, "", 0, 0.0
        self.lists: list[dict] = []
        self._tuner, self._tuner_was = "", None

        self.room.message.connect(self._message)
        self.room.voice.connect(self.mics.phone_voice)
        self.room.status.connect(self._status)
        self.mics.changed.connect(self.devicesChanged)
        self.pads.action.connect(self.action)
        self.pads.changed.connect(self._pads)
        self.stage.finished.connect(lambda _: self._after_song())
        self._gone_t = QTimer(self)  # un celular que se corta un segundo y vuelve no merece un cartel
        self._gone_t.setSingleShot(True)
        self._gone_t.setInterval(2500)
        self._gone_t.timeout.connect(self._phones_gone)
        self.mics.lost.connect(lambda _: self._gone_t.start())
        self._mix_t = QTimer(self)
        self._mix_t.setSingleShot(True)
        self._mix_t.setInterval(80)
        self._mix_t.timeout.connect(self._send_mix)
        self._pref_out: dict[str, Any] = {}
        self._pref_t = QTimer(self)
        self._pref_t.setSingleShot(True)
        self._pref_t.setInterval(250)
        self._pref_t.timeout.connect(self._send_prefs)
        self._watch = QTimer(self)  # ¿se desenchufó la placa de sonido?
        self._watch.setInterval(1000)
        self._watch.timeout.connect(self._check_sound)
        # la cola avanza sola: si la pantalla está libre y alguien anotó un tema (desde el celular), arranca solo
        self.idle = False
        self._auto = QTimer(self)
        self._auto.setSingleShot(True)
        self._auto.setInterval(5000)
        self._auto.timeout.connect(self._auto_go)
        self._auto_qid: int | None = None
        self._snoozed: int | None = None  # "Esperar": ese tema no arranca solo

    def start(self) -> None:
        self.open_sound()
        self._watch.start()
        self.pads.start()
        self.room.start()
        self.news.start()

    def stop(self) -> None:
        self._watch.stop()
        self.take.stop()
        self.save_local()
        self.pads.stop()
        self.room.stop()
        self.mics.use([])
        self.motor.close()

    # ---- propiedades ----
    songs = Property(QObject, lambda s: s.view_model, constant=True)
    stageObj = Property(QObject, lambda s: s.stage, constant=True)
    lobbyObj = Property(QObject, lambda s: s.lobby, constant=True)
    newsObj = Property(QObject, lambda s: s.news, constant=True)
    takeObj = Property(QObject, lambda s: s.take, constant=True)
    prefsMap = Property("QVariant", lambda s: s.prefs, notify=prefsChanged)
    playerList = Property("QVariant", lambda s: s.players, notify=playersChanged)
    roomMap = Property("QVariant", lambda s: s._room_view(), notify=roomChanged)
    infoMap = Property("QVariant", lambda s: s.info, notify=infoChanged)
    songLists = Property("QVariant", lambda s: s.lists, notify=listsChanged)
    tunerSource = Property(str, lambda s: s._tuner, notify=tunerChanged)
    modeName = Property(str, lambda s: s.mode, notify=modeChanged)
    modes = Property("QVariant", lambda s: [{"id": k, **v} for k, v in J.MODES.items()], constant=True)
    presets = Property("QVariant", lambda s: [{"v": k, "t": t} for k, t in J.MIX_PRESETS.items()], constant=True)
    instruments = Property("QVariant", lambda s: [{"id": k, **v} for k, v in INSTRUMENTS.items()], constant=True)
    online = Property(bool, lambda s: s.room.ok, notify=onlineChanged)
    padKind = Property(str, lambda s: s._pad[0], notify=padChanged)
    padCount = Property(int, lambda s: s._pad[1], notify=padChanged)
    mixMap = Property("QVariant", lambda s: s.mix, notify=roomChanged)
    hasBacking = Property(bool, lambda s: s.motor.has_backing, notify=roomChanged)
    outputs = Property("QVariant", lambda s: s._outputs(), notify=devicesChanged)
    outputId = Property(str, lambda s: s.local.get("output", ""), notify=devicesChanged)
    sources = Property("QVariant", lambda s: s.mics.sources(), notify=devicesChanged)
    songTotal = Property(int, lambda s: len(s.songs_by_id), notify=busyChanged)
    soundOk = Property(bool, lambda s: s.sound_ok, notify=soundChanged)
    wipCount = Property(int, lambda s: s._wip, notify=wipChanged)  # temas en camino (cambia poco: no rearma nada)
    appMode = Property(str, lambda s: s.local.get("app_mode", "karaoke"), notify=appModeChanged)

    @Slot(str)
    def setAppMode(self, m: str) -> None:
        """Karaoke (simple: temas y cantar) o Ensayo (acordes, instrumentos, metrónomo)."""
        if m in ("karaoke", "ensayo") and m != self.local.get("app_mode"):
            self.local["app_mode"] = m
            self.save_local()
            self.appModeChanged.emit()

    @Slot(bool)
    def setIdle(self, on: bool) -> None:
        if on and not self.idle:
            self._snoozed = None  # "Esperar" vale hasta salir de Temas: al volver se vuelve a avisar
        self.idle = on
        self._check_auto()

    @Slot(bool)
    def setDialogs(self, on: bool) -> None:
        """Hay una ventana abierta: la cola espera a que se cierre."""
        if on != self._dialogs:
            self._dialogs = on
            self._check_auto()

    def _check_auto(self) -> None:
        """¿Hay un tema listo en la cola y nadie usando la pantalla? Se avisa y arranca a los 5 segundos."""
        q = [x for x in self.room_state.get("queue") or [] if x.get("song")]
        first = next((x for x in q if x["song"]["status"] == "ready"), None)
        free = self.idle and not self._dialogs and self.stage.state == "off" and not self.room_state.get("now") and self.room.ok
        if first and free and first["qid"] != self._snoozed:
            if self._auto_qid != first["qid"]:
                self._auto_qid = first["qid"]
                self._auto.start()
                names = " + ".join(p["name"] for p in first.get("players_info") or []) or "quien quiera"
                self.upNext.emit({"title": first["song"].get("track") or first["song"].get("title"), "who": names,
                                  "cover": self.view(first["song"])["cover"], "seconds": 5})
        elif self._auto_qid is not None:
            self.cancelAuto()

    @Slot()
    def cancelAuto(self) -> None:
        if self._auto_qid is not None:
            self._auto.stop()
            self._auto_qid = None
            self.upNext.emit(None)

    @Slot()
    def waitUpNext(self) -> None:
        self._snoozed = self._auto_qid
        self.cancelAuto()

    @Slot()
    def playUpNext(self) -> None:
        if self._auto_qid is not None:
            self._auto.stop()
            self._auto_go()

    def _auto_go(self) -> None:
        self._auto_qid = None
        self.upNext.emit(None)
        if self.idle and self.stage.state == "off":
            self.nextInQueue()

    def _busy_changed(self) -> None:
        n = sum(map(on_the_way, self.songs_by_id.values()))
        if n != self._wip:
            self._wip = n
            self.wipChanged.emit()
        self.busyChanged.emit()

    @Property("QVariant", notify=busyChanged)
    def preparing(self) -> list[dict]:
        """Temas en camino: los que todavía no se pueden cantar y los que fallaron."""
        return [self.view(x) for x in sorted(self.songs_by_id.values(), key=lambda x: x["id"])
                if on_the_way(x)]

    @Property("QVariant", notify=busyChanged)
    def procView(self) -> dict:
        """La cola de preparación (de a un tema): el que se está haciendo, los que esperan y los que fallaron."""
        p = self.proc
        held, waits = set(p.get("held") or []), p.get("waits") or {}
        items = []
        for k, sid in enumerate(p.get("order") or []):
            s = self.songs_by_id.get(sid)
            if not s:
                continue
            v = self.view(s)
            cur = sid == p.get("current")
            v.update(current=cur, held=sid in held or (bool(p.get("hold_all")) and not cur), wait=int(waits.get(str(sid), 0)),
                     place=k + 1, step=p.get("step") or "" if cur else "")
            items.append(v)
        errors = [self.view(x) for x in sorted(self.songs_by_id.values(), key=lambda x: x["id"]) if x["status"] == "error"]
        cur = next((x for x in items if x["current"]), None)
        return {"items": items, "errors": errors, "holdAll": bool(p.get("hold_all")), "count": len(items), "jobs": p.get("jobs") or [],
                "current": cur, "busy": bool(items or errors)}

    dawChanged = Signal()
    dawState = Property("QVariant", lambda s: s.daw, notify=dawChanged)

    @Slot(int, bool, bool)
    def exportDaw(self, sid: int, midi: bool, sampler: bool) -> None:
        """Guardar las pistas separadas (y los MIDI o la carpeta para sampler si se piden) para abrirlas en Ableton o cualquier DAW."""
        self.daw = {"sid": sid, "p": 0.0, "text": "Empezando", "folder": "", "error": ""}
        self.dawChanged.emit()

        def ok(v: dict) -> None:
            self.daw = {**self.daw, "sid": sid, "p": 1.0, "text": "Listo", "folder": v["folder"]}
            self.dawChanged.emit()
            self.toast(f"Pistas guardadas: {v['track']}")

        def err(e: str) -> None:
            self.daw = {**self.daw, "sid": sid, "error": e or "No se pudieron guardar"}
            self.dawChanged.emit()

        self.api("POST", f"/api/songs/{sid}/daw", {"midi": midi, "sampler": sampler}, ok, err)

    @Slot(int, int, float, int)
    def exportMix(self, sid: int, key: int, tempo: float, cents: int) -> None:
        """Un archivo con la mezcla que se está escuchando."""
        self.toast("Guardando la mezcla…")
        self.api("POST", f"/api/songs/{sid}/mix", {"mix": {k: v for k, v in self.mix.items() if k != "preset"},
                                                   "key": key, "tempo": tempo, "cents": cents},
                 lambda v: self._saved("mix", v["file"]))

    # ---- lo que guarda el usuario ----
    outDir = Property(str, lambda s: s.prefs.get("out_dir") or str(out_root()), notify=prefsChanged)

    def _saved(self, kind: str, file: str) -> None:
        self._last_saved[kind] = file
        self.toast(f"Guardado en {Path(file).parent.parent.name if self.prefs.get('out_dir') else 'Música'}: {Path(file).name}")

    @Slot("QVariant")
    def setOutDir(self, url: Any) -> None:
        """La carpeta donde se guardan mezclas, pistas y cifrados. Vacío = Música."""
        url = unwrap(url)
        path = QUrl(url.toString() if isinstance(url, QUrl) else str(url)).toLocalFile() if url else ""
        if path:
            path = str(Path(path))
            try:  # ¿se puede escribir ahí?
                probe = Path(path) / ".karaokeh-prueba"
                probe.write_bytes(b"")
                probe.unlink()
            except OSError:
                self.toast("En esa carpeta no se puede guardar: elegí otra")
                return
        self.setPref("out_dir", path)
        self.toast(f"Se guarda en {self.prefs['out_dir'] or 'Música'}")

    @Slot(str)
    def openOut(self, kind: str) -> None:
        """Abre el explorador donde quedó lo guardado, con el último archivo marcado."""
        file = self._last_saved.get(kind)
        if file and Path(file).exists() and self.open_files:
            if sys.platform == "win32":
                subprocess.Popen(f'explorer /select,"{file}"')
                return
            if sys.platform == "darwin":
                subprocess.Popen(["open", "-R", file])
                return
        try:
            root = out_root(self.prefs.get("out_dir", ""))
        except RuntimeError as e:
            self.toast(str(e))
            return
        sub = root / OUT.get(kind, "")
        self.openFolder(str(sub if sub.exists() else root))

    @Slot(int, int, int)
    def savePdf(self, sid: int, key: int, capo: int) -> None:
        """El cifrado en PDF, y lo abre."""
        from PySide6.QtGui import QDesktopServices

        from . import cifrado
        from ..daw import safe_name

        def got(d: dict) -> None:
            s = self.songs_by_id.get(sid) or {}
            name, artist = s.get("track") or s.get("title") or "Tema", s.get("artist") or ""
            ch = Chords(d.get("acordes"), key, capo, self.prefs.get("chord_names") == "latin",
                        lyric_sections(d["lines"], float(s.get("duration") or 0), J.chorus_set(d["lines"])))
            try:
                root = out_root(self.prefs.get("out_dir", ""))
            except RuntimeError as e:
                self.toast(str(e))
                return
            out = root / OUT["pdf"] / (safe_name(f"{artist} - {name}" if artist else name) + (f" ({key:+d})" if key else "") + ".pdf")
            try:
                cifrado.save(out, name, artist, ch, d["lines"], float(s.get("lyrics_offset") or 0),
                             {"darwin": "Menlo", "linux": "DejaVu Sans Mono"}.get(sys.platform, "Consolas"))
            except (RuntimeError, OSError) as e:
                self.toast(f"No se pudo guardar el PDF: {e}")
                return
            self._saved("pdf", str(out))
            if self.open_files:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))

        self.detail(sid, got, fresh=True)

    @Slot(str, int)
    def procAction(self, action: str, sid: int) -> None:
        body: dict[str, Any] = {"action": action}
        if sid > 0:
            body["song_id"] = sid
        self.api("POST", "/api/proc", body, self._message)

    def _outputs(self) -> list[dict]:
        return [{"v": "", "t": {"darwin": "La de la Mac", "linux": "La del sistema"}.get(sys.platform, "La de Windows")}] + [{"v": d["id"], "t": d["name"]} for d in self.mics.outs]

    def _room_view(self) -> dict:
        r = self.room_state

        def item(q: dict) -> dict:
            return {"qid": q["qid"], "mode": q["mode"], "modeLabel": J.MODES[q["mode"]]["label"],
                    "song": self.view(q["song"]), "players": [
                        {"name": p["name"], "avatar": p["avatar"], "color": p["color"]} for p in q["players_info"]]}

        return {"queue": [item(q) for q in r["queue"] if q.get("song")], "ranking": r["ranking"], "recent": [
            {**x, "track": x["track"] or x["title"]} for x in r["recent"]], "phones": [m["name"] for m in r["mics"]]}

    def cached_view(self, sid: int) -> dict:
        """La vista de un tema se arma una vez (antes se armaba de nuevo por cada dato que pedía cada tarjeta)."""
        v = self._views.get(sid)
        if v is None:
            v = self._views[sid] = self.view(self.songs_by_id[sid])
        return v

    def view(self, s: dict) -> dict:
        """Lo que necesita la pantalla de un tema."""
        sid = s["id"]
        cover = Path(self.song_folder(sid)) / "cover.jpg"
        url = ""
        if (s.get("thumbnail") or "").startswith("/media/") or (not s.get("thumbnail") and cover.exists()):
            url = QUrl.fromLocalFile(str(cover)).toString() + f"?{s.get('rev', 0)}"
        elif s.get("thumbnail"):
            url = s["thumbnail"]
        ready = s["status"] == "ready"
        title = s.get("track") or s.get("title") or ""
        if title.startswith("http") or not title:
            title = "Buscando el tema…"
        return {"sid": sid, "title": title, "artist": s.get("artist") or "", "cover": url,
                "status": s["status"], "stage": re.sub(r"\s+", " ", s.get("stage") or STATUS.get(s["status"], "")),
                "progress": float(s.get("progress") or 0), "favorite": bool(s.get("favorite")), "duet": bool(s.get("duet")),
                "best": int(s.get("best_score") or 0), "bestName": s.get("best_name") or "", "ready": ready,
                "refining": ready and not s.get("done", 1), "duration": fmt_time(s.get("duration")),
                "seconds": float(s.get("duration") or 0), "source": s.get("source") or "", "error": s.get("error") or "",
                "plays": int(s.get("play_count") or 0), "language": (s.get("language") or "").upper(),
                "key": int((s.get("options") or {}).get("key") or 0), "chords": s.get("chords") or "",
                "bpm": int(round(float(s.get("bpm") or 0))), "songKey": s.get("song_key") or "",
                "genre": s.get("genre") or "", "state": (s.get("options") or {}).get("state") or "",
                "practice": f"🕑 {spell_time(s['practice_s'])}" if (s.get("practice_s") or 0) >= 60 else "", "notes": (s.get("options") or {}).get("notes") or ""}

    def song_folder(self, sid: int) -> str:
        return str(self.s.song_dir(sid))

    def player(self, pid: int | None) -> dict | None:
        return next((p for p in self.players if p["id"] == pid), None) if pid else None

    # ---- avisos ----
    @Slot(str)
    def toast(self, text: str) -> None:
        self.toasted.emit(text)

    @Slot(str)
    def sfx(self, name: str) -> None:
        self.motor.sfx(name)

    def rumble(self, strength: float, ms: int) -> None:
        if self.prefs["pad_rumble"]:
            self.pads.rumble(strength, ms)

    def _api_error(self, text: str) -> None:
        self.sfx("error")
        self.toast(text)

    def _pads(self, kind: str, n: int) -> None:
        was, self._pad = self._pad, (kind, n)
        if was != self._pad:
            self.padChanged.emit()
            if n != was[1]:
                self.toast("Mando conectado" if n > was[1] else "Se desconectó un mando")
                if n > was[1]:
                    self.pads.light(J.SLOT_COLORS[0])

    # ---- datos ----
    def _status(self, ok: bool) -> None:
        self.onlineChanged.emit()
        if ok:
            self.api.get("/api/settings", self._got_prefs)
            self.api.get("/api/players", self._got_players)
            self.refresh_songs()
            self.api.get("/api/proc", self._message, lambda e: None)
            self.api.get("/api/info", self._got_info, lambda e: None)

    def _got_info(self, v: dict) -> None:
        self.info = v
        self.infoChanged.emit()
        if "gpu" not in v:  # el cerebro todavía está mirando la placa de video
            QTimer.singleShot(5000, lambda: self.api.get("/api/info", self._got_info, lambda e: None))

    def _got_prefs(self, v: dict) -> None:
        self.prefs = {**DEFAULTS, **v, **self._pref_out}
        self._apply_prefs()

    def _got_players(self, v: list) -> None:
        self.players = v
        self.playersChanged.emit()
        self.lobby.changed.emit()

    def refresh_songs(self) -> None:
        def got(v: list) -> None:
            self.songs_by_id = {s["id"]: s for s in v}
            self._views.clear()
            self.model.reset()
            self._busy_changed()

        self.api.get("/api/songs", got)
        self.api.get("/api/lists", lambda v: (setattr(self, "lists", v), self.listsChanged.emit()))

    def upsert(self, song: dict | None) -> None:
        if not song:
            return
        sid = song["id"]
        old = self.songs_by_id.get(sid, {})
        self.songs_by_id[sid] = {**old, **song}
        self._views.pop(sid, None)
        self.view_model.touched(sid)
        self.model.upsert(sid)
        mine = [q for q in self.room_state.get("queue") or [] if (q.get("song") or {}).get("id") == sid]
        for q in mine:  # la cola muestra el avance, y arranca sola cuando el tema queda listo
            q["song"] = self.songs_by_id[sid]
        if mine:
            self.roomChanged.emit()
        if old.get("genre") != song.get("genre") or old.get("artist") != song.get("artist"):
            self.view_model.artistsChanged.emit()
        if old and old.get("status") not in (None, "ready") and song["status"] == "ready":
            self.toast(f"Lista para cantar: {song.get('track') or song.get('title')}")
            self.sfx("great")
            self.songReady.emit(sid)
        if old.get("rev") != song.get("rev"):
            self._details.pop(sid, None)
            if self.lobby.song.get("id") == sid:  # llegaron los acordes (o la letra) mientras se prepara el tema
                self.lobby.song = self.songs_by_id[sid]
                self.detail(sid, self.lobby._got, fresh=True)
        self._busy_changed()
        self.loader.song_changed(self.songs_by_id[sid])
        self.stage.song_changed(self.songs_by_id[sid])

    def detail(self, sid: int, cb: Callable[[dict], None], fresh: bool = False) -> None:
        """Letra, notas, récords y dificultad de un tema (se recuerda hasta que cambie)."""
        if not fresh and sid in self._details:
            cb(self._details[sid])
            return
        folder = Path(self.song_folder(sid))

        def read(name: str) -> dict:
            try:
                return json.loads((folder / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                return {}

        lines, pitch = read("lyrics.json").get("lines") or [], read("pitch.json") or None
        acordes = correcciones.load(folder)
        ch = sorted(J.chorus_set(lines))
        old = self._details.get(sid, {})
        d = {"info": self.files(sid), "lines": lines, "pitch": pitch, "scores": old.get("scores", []),
             "duet": any(x.get("part") == "b" for x in lines), "chorus": lines[ch[0]]["start"] if ch else None,
             "difficulty": J.song_difficulty(pitch, lines), "acordes": acordes, "toques": read("toques.json") or None}
        self._details[sid] = d
        if fresh:  # para cantar no hacen falta los récords: no se espera a nadie
            QTimer.singleShot(0, lambda: cb(d))
            return

        def scores(v: list | None) -> None:
            d["scores"] = v or []
            cb(d)

        self.api.get(f"/api/songs/{sid}/scores", scores, lambda e: cb(d))

    def files(self, sid: int) -> dict:
        """Qué pistas hay en el disco. Se mira acá mismo: la pantalla no depende de que el cerebro esté libre."""
        d = Path(self.song_folder(sid))
        live = 0.0
        try:
            if (d / "live" / "vocals.pcm").exists():
                live = int((d / "live" / "frames").read_text()) / 44100
        except (OSError, ValueError):
            pass
        return {"folder": str(d), "stems": sorted(p.stem for p in (d / "stems").glob("*.flac")), "live_seconds": live}

    @Slot(int, QJSValue)
    def songDetail(self, sid: int, cb: QJSValue) -> None:
        def done(d: dict) -> None:
            cb.call([self._js({"difficulty": d["difficulty"], "scores": d["scores"][:3], "chorus": d["chorus"] or -1,
                               "lines": d["lines"], "stems": d["info"]["stems"]})])

        self.detail(sid, done)

    def _js(self, v: Any) -> QJSValue:
        return self.engine.toScriptValue(v)

    @Slot(str, str, "QVariant", QJSValue)
    def call(self, method: str, path: str, body: Any, cb: QJSValue) -> None:
        """Pedido directo desde la pantalla: cb(datos, error)."""
        body = unwrap(body)
        fn = cb if cb.isCallable() else None

        def ok(v: Any) -> None:
            if isinstance(v, dict) and "status" in v and "track" in v:
                self.upsert(v)
            if fn:
                fn.call([self._js(v), QJSValue("")])

        def err(e: str) -> None:
            self._api_error(e)
            if fn:
                fn.call([QJSValue(), QJSValue(e)])

        self.api(method, path, body, ok, err)

    @Slot()
    def reloadPlayers(self) -> None:
        self.api.get("/api/players", self._got_players)

    @Slot("QVariant")
    def send(self, msg: Any) -> None:
        self.room.send(unwrap(msg))

    @Slot("QVariant")
    def importFiles(self, urls: Any) -> None:
        paths = [QUrl(str(u.toString() if isinstance(u, QUrl) else u)).toLocalFile() for u in unwrap(urls)]

        def done(v: dict) -> None:
            for e in v["errors"]:
                self.toast(e)
            if v["added"]:
                self.sfx("great")
                self.toast(f"Agregando {len(v['added'])} {'tema' if len(v['added']) == 1 else 'temas'}")

        self.api("POST", "/api/import", {"paths": [p for p in paths if p]}, done)

    # ---- sala ----
    def _message(self, m: dict) -> None:
        kind = m["type"]
        if kind == "room":
            if self._first_room and m.get("now"):  # se cerró a mitad de un tema: al volver no arranca sola
                m["now"] = None
                self.room.send({"type": "stop"})
            self._first_room = False
            self.room_state = m
            self.mics.set_phones(m["mics"])
            self._got_mix(m["options"])
            self._meet(m)
            now = m.get("now")
            boot, self._boot = self._boot, m.get("boot", "")
            if boot and self._boot != boot and self.stage.item and self.stage.state != "off":
                # el cerebro se reinició con un tema sonando: se le vuelve a decir cuál es, sin cortarlo
                it = self.stage.item
                self.stage.item["seen"] = False
                self.stage.last_qid = 0
                self._resume = it["song"]["id"]
                self.room.send({"type": "play_now", "song_id": it["song"]["id"], "mode": it["setup"]["mode"],
                                "players": [p["id"] for p in self.stage.players if p["id"]], "setup": it["setup"]})
                return
            if self._resume and now and (now.get("song") or {}).get("id") == self._resume and self.stage.item:
                self._resume = 0
                self.stage.item["qid"] = self.stage.last_qid = now["qid"]
            if now and now.get("song") and self.stage.state == "off" and now["qid"] != self.stage.last_qid:
                if now["song"]["id"] not in self.songs_by_id:
                    self.songs_by_id[now["song"]["id"]] = now["song"]
                self.stage.start(now)
            elif not now and self.stage.state in ("playing", "paused", "loading", "count") and self.stage.item \
                    and self.stage.item.get("seen"):
                self.stage.quit()
            elif now and self.stage.item and now["qid"] == self.stage.item["qid"]:
                self.stage.item["seen"] = True
            self._check_auto()
        elif kind == "song":
            self.upsert(m["song"])
            if m["song"].get("status") == "ready":
                self._check_auto()
        elif kind == "options":
            self._got_mix(m["options"])
        elif kind == "lists":
            self.lists = m["lists"]
            self.listsChanged.emit()
        elif kind == "deleted":
            sid = m["song_id"]
            self.model.drop(sid)  # primero sale de la lista y después se olvida (si no, la lista lo busca y falla)
            self.songs_by_id.pop(sid, None)
            self._views.pop(sid, None)
            self._details.pop(sid, None)
            self.view_model.touched(sid)
            self.view_model.artistsChanged.emit()
            self._busy_changed()
        elif kind == "control":
            act = m.get("action") or ""
            self.stage.control(act, float(m.get("value") or 0))
            if act in ("key_step", "tempo_step", "key", "tempo") and self.stage.state != "off":  # desde un celular
                st = self.stage
                self.toast(f"Tono {st.toneKey:+d}" if act.startswith("key") and st.toneKey else "Tono original"
                           if act.startswith("key") else f"Velocidad {round(st.speed * 100)} %")
        elif kind == "settings":
            self._got_prefs(m["prefs"])
        elif kind == "notice":
            self.toast(m["text"])
        elif kind == "daw":
            if self.daw.get("sid") == m["song_id"] and not self.daw.get("folder"):
                self.daw = {**self.daw, "p": m["p"], "text": m["text"]}
                self.dawChanged.emit()
        elif kind == "proc":
            self.proc = m
            self.busyChanged.emit()

    def _got_mix(self, options: dict) -> None:
        for k, v in options.items():
            if k not in self._mix_out:
                self.mix[k] = v
        self.push_mix()
        self.roomChanged.emit()

    def _meet(self, m: dict) -> None:
        """Alguien que se anotó recién desde su celular: se lo suma a los jugadores ya, así canta con su nombre."""
        known = {p["id"] for p in self.players}
        new = {p["id"]: p for q in [m.get("now") or {}, *(m.get("queue") or [])] for p in q.get("players_info") or []
               if p.get("id") and p["id"] not in known}
        if new:
            self.players = [*self.players, *new.values()]
            self.playersChanged.emit()

    def _phones_gone(self) -> None:
        if self.stage.state not in ("playing", "paused", "count"):
            return
        for p in self.stage.players:
            if parse(p["source"])[0] == "phone" and p["source"] not in self.mics.voices:
                self.toast(f"Se cortó el celular de {p['name']}. Si lo vuelve a abrir, sigue solo.")

    def _after_song(self) -> None:
        self.roomChanged.emit()

    @Slot()
    def nextInQueue(self) -> None:
        if self.stage.state != "off" or time.monotonic() - self._next_at < 1:  # dos toques seguidos no saltean un tema
            return
        q = [x for x in self.room_state.get("queue") or [] if x.get("song")]
        if q and not any(x["song"]["status"] == "ready" for x in q):
            self.toast("El próximo tema todavía se está preparando: arranca solo cuando esté")
            return
        self._next_at = time.monotonic()
        self.room.send({"type": "next"})

    # ---- modo, mezcla, voz ----
    @Slot(str)
    def setMode(self, mode: str) -> None:
        self.set_mode(mode)

    def set_mode(self, mode: str) -> None:
        if mode in J.MODES and mode != self.mode:
            self.mode = self.local["mode"] = mode
            self.save_local()
            self.modeChanged.emit()

    @Slot()
    def nextSoon(self) -> None:
        """Arranca la cola apenas el cerebro avise que ya tiene los temas de la lista."""
        QTimer.singleShot(350, self.nextInQueue)

    # ---- afinador ----
    @Slot()
    def tunerStart(self) -> None:
        self.mics.refresh()
        devs = [x["key"] for x in self.mics.sources() if x["kind"] == "dev"]
        self._tuner_was = set(self.mics.wanted)
        want = self.local.get("take_mic") or self.local.get("tuner_mic") or ""
        self.tunerPick(want if want in devs else devs[0] if devs else "")

    @Slot(str)
    def tunerPick(self, key: str) -> None:
        self._tuner = key
        if key:
            self.local["tuner_mic"] = key
            self.save_local()
        self.motor.k.ke_monitor(0.0, 0.0)  # afinar no se escucha por los parlantes
        self.mics.use([*(self._tuner_was or ()), key] if key else list(self._tuner_was or ()))
        if self.mics.error:
            self.toast(self.mics.error)
        self.tunerChanged.emit()

    @Slot(result="QVariant")
    def tunerRead(self) -> dict:
        v = self.mics.voices.get(self._tuner)
        midi, level = self.motor.tuner(v) if v is not None else (-1.0, 0.0)
        return {"midi": midi, "level": level}

    @Slot()
    def tunerStop(self) -> None:
        if self._tuner_was is not None:
            self.mics.use(list(self._tuner_was))
            self._tuner_was, self._tuner = None, ""
            self.apply_voice()

    # ---- el tono de cada uno ----
    def tone_for(self, pid: int | None, song: dict) -> int:
        """El tono con el que esa persona cantó este tema la última vez; si nunca, el que tiene el tema."""
        mine = self.local.get("tones", {}).get(str(pid), {}).get(str(song.get("id"))) if pid else None
        return int(mine if mine is not None else (song.get("options") or {}).get("key") or 0)

    def keep_tone(self, pid: int, sid: int, key: int) -> None:
        self.local.setdefault("tones", {}).setdefault(str(pid), {})[str(sid)] = int(key)
        self.save_local()

    def remember_tone(self, song: dict, setup: dict, what: dict, players: list[int | None]) -> None:
        """Se cambió el tono, la velocidad o el metrónomo con el tema sonando: queda para la próxima."""
        what = {k: v for k, v in what.items() if k in ENSAYO}
        if self.lobby.song.get("id") == song["id"] and self.lobby.opts.get("instrument", "voz") == setup.get("instrument", "voz"):
            self.lobby.sync(what)
            return
        if setup.get("mode") == "solo" and players and players[0] and "key" in what:
            self.keep_tone(players[0], song["id"], what.pop("key"))
        what.pop("metronome", None)
        if what:
            self.api("PATCH", f"/api/songs/{song['id']}", {"options": what}, self.upsert)

    def practiced(self, song: Any) -> None:
        if isinstance(song, dict) and "id" in song:
            self.upsert(song)
            if self.lobby.song.get("id") == song["id"]:
                self.lobby.changed.emit()

    def push_mix(self) -> None:
        self.motor.mix(self.take.mix() if self.take.playing else self.mix)

    def set_mix(self, o: dict[str, Any]) -> None:
        self.mix.update(o)
        self._mix_out.update(o)
        self.push_mix()
        self._mix_t.start()
        self.roomChanged.emit()

    @Slot(str, float)
    def setKnob(self, name: str, v: float) -> None:
        self.set_mix({name: round(v, 3), **({} if name == "master" else {"preset": "custom"})})

    @Slot(str)
    def setPreset(self, name: str) -> None:
        guide = self.stage.setup.get("guide", self.prefs["guide_default"])
        self.set_mix({**J.preset_mix(name, guide), "preset": name})

    def _send_mix(self) -> None:
        self.room.send({"type": "options", "options": self._mix_out})
        self._mix_out = {}

    def apply_voice(self) -> None:
        p, m = self.prefs, self.motor
        st = self.stage
        on = st.state != "off"
        if st.rehearsing if on else self.lobby.song and self.lobby.practicing_now:
            m.fx(0.0, "off", None)  # un instrumento se graba tal cual, y no sale por los parlantes (se acoplaría)
            m.k.ke_monitor(0.0, 0.0)
        else:
            m.fx(p["noise_gate"], p["autotune"], J.scale_of(st.pitch, int(st.setup.get("key", 0))) if on else None)
            m.k.ke_monitor(p["monitor_volume"] if p["monitor"] else 0.0, p["reverb"])
        self.mics.set_phone_audio(p["phone_audio"])

    def _apply_prefs(self) -> None:
        p, m = self.prefs, self.motor
        m.sfx_on = p["ui_sounds"]
        m.k.ke_sfx_volume(p["ui_volume"] * 0.6)
        m.k.ke_preview_volume(p["preview_volume"] * 0.4)  # de fondo mientras se elige: más bajo que antes
        m.k.ke_delay(p["tv_delay"])
        m.k.ke_guard(int(p["anti_feedback"]), 0)
        self.apply_voice()
        self.stage.metro()
        self.prefsChanged.emit()

    @Slot(str, "QVariant")
    def setPref(self, k: str, v: Any) -> None:
        v = unwrap(v)
        if self.prefs.get(k) == v:
            return
        self.prefs[k] = self._pref_out[k] = v
        if k == "instrument":  # el de siempre manda sobre el último que se eligió
            self.local.pop("instrument", None)
            self.save_local()
        self._apply_prefs()
        self._pref_t.start()

    def _send_prefs(self) -> None:
        out, self._pref_out = self._pref_out, {}
        self.api("POST", "/api/settings", out)

    @Slot()
    def resetPrefs(self) -> None:
        self.api("POST", "/api/settings", {"_reset": True}, self._got_prefs)

    @Slot()
    def resetAi(self) -> None:
        """Los modelos y la placa, como los eligió el instalador para esta máquina (no los de una con buena placa)."""
        base = {**DEFAULTS, **machine_defaults()}
        self.api("POST", "/api/settings", {k: base[k] for k in (
            "ai_voice", "ai_backing", "ai_band", "whisper_model", "ai_passes", "ai_device", "ai_reserve")}, self._got_prefs)

    def save_local(self) -> None:
        try:
            self.local_path.parent.mkdir(parents=True, exist_ok=True)
            self.local_path.write_text(json.dumps(self.local, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            log.warning("No se pudo guardar pantalla.json")

    # ---- sonido ----
    def open_sound(self, quiet: bool = False) -> None:
        rate = self.motor.k.ke_rate()
        self.sound_ok = self.motor.output(self.local.get("output", ""))
        if not self.sound_ok and not quiet:
            self.toast("No se encontró una salida de sonido")
        if self.motor.k.ke_rate() != rate:  # otra frecuencia: hay que volver a cargar las pistas
            self.take.stop()
            self.take.stop_play()
            self.loader.cancel()
            if self.stage.state != "off":
                self.stage.new_sound()
            elif self.lobby._meter.isActive():
                self.lobby.prepare()
        self.soundChanged.emit()

    def _check_sound(self) -> None:
        if self.motor.k.ke_lost() or not self.sound_ok:
            self.open_sound(quiet=True)

    @Slot(str)
    def setOutput(self, dev: str) -> None:
        self.local["output"] = dev
        self.save_local()
        self.open_sound()
        self.devicesChanged.emit()
        self.sfx("fanfare")

    @Slot()
    def refreshDevices(self) -> None:
        self.mics.refresh()

    @Slot(bool)
    def testMics(self, on: bool) -> None:
        """Ajustes → Micrófonos: abre todos para ver cuál se mueve."""
        if self.stage.state != "off":
            return
        self.mics.use([s["key"] for s in self.mics.sources() if s["kind"] != "none" and s["key"][-2:] not in (":L", ":R")]
                      if on else [])
        self.apply_voice()

    @Slot(result="QVariant")
    def micLevels(self) -> list[dict]:
        out = []
        for s in self.mics.sources():
            if s["key"] in self.mics.voices:
                note, lv = self.mics.read(s["key"])
                out.append({"label": s["label"], "kind": s["kind"], "level": min(1.0, lv ** 0.5 * 2.3),
                            "note": J_NOTES[round(note) % 12] if note else "", "ms": self.mics.latency_ms(s["key"])})
        return out

    @Slot(result="QVariant")
    def bands(self) -> list[float]:
        return self.motor.bands()

    @Slot(result=float)
    def energy(self) -> float:
        return self.motor.k.ke_energy()

    # ---- avance del tema ----
    @Slot(int)
    def preview(self, sid: int) -> None:
        s = self.songs_by_id.get(sid)
        if not s or s["status"] != "ready" or not self.prefs["previews"] or self.stage.state != "off":
            self.preview_stop()
            return

        def got(d: dict) -> None:
            if self._want_preview == sid:
                at = max(0.0, d["chorus"] - 1.5) if d["chorus"] else (s["duration"] or 120) * 0.3
                self.listen(sid, at, 25.0, d["info"]["stems"])

        self._want_preview = sid
        self.detail(sid, got)

    def listen(self, sid: int, at: float, seconds: float, stems: list[str]) -> None:
        names = ["vocals"] + (["drums", "bass", "other"] if "drums" in stems else ["instrumental"])
        self.motor.preview(Path(self.song_folder(sid)) / "stems", names, at, seconds)

    @Slot(int, float)
    def listenFrom(self, sid: int, at: float) -> None:
        """El editor: escuchar el tema original desde un momento."""
        self._want_preview = None
        self.detail(sid, lambda d: self.listen(sid, at, 45.0, d["info"]["stems"]))

    @Slot(result=float)
    def listenPos(self) -> float:
        return self.motor.k.ke_preview_pos()

    _want_preview: int | None = None

    @Slot()
    def previewStop(self) -> None:
        self.preview_stop()

    def preview_stop(self) -> None:
        self._want_preview = None
        self.motor.k.ke_preview_stop()

    # ---- varios ----
    @Slot(int, result="QVariant")
    def songInfo(self, sid: int) -> dict:
        s = self.songs_by_id.get(sid)
        return self.view(s) if s else {"sid": 0, "title": "", "artist": "", "cover": "", "duration": "", "ready": False,
                                       "status": "", "favorite": False}

    @Slot(int, result="QVariant")
    def songRaw(self, sid: int) -> dict:
        return self.songs_by_id.get(sid) or {}

    @Slot(int)
    def forget(self, sid: int) -> None:
        self._details.pop(sid, None)

    @Slot(int, str, bool)
    def redoChords(self, sid: int, url: str, offline: bool) -> None:
        self.api("POST", f"/api/songs/{sid}/chords", {"url": url, "offline": offline},
                 lambda _: self.toast("Sacando los acordes de nuevo…"))

    @Slot()
    def copyDiagnostics(self) -> None:
        """Versión, equipo, ajustes y los últimos avisos, sin el nombre de usuario ni las carpetas de la PC."""
        import platform

        from PySide6.QtGui import QGuiApplication

        i, logs = self.info, self.s.data_dir / "logs"
        out = [f"KaraokeH {__version__} · {platform.platform()}",
               f"Placa: {i.get('gpu_name') or 'sin NVIDIA'} {i.get('vram_gb') or ''} GB · {len(self.songs_by_id)} temas",
               "Ajustes cambiados: " + json.dumps({k: v for k, v in self.prefs.items() if DEFAULTS.get(k) != v and k != "out_dir"},
                                                  ensure_ascii=False)]
        for name in ("pantalla.anterior.log", "pantalla.log", "cerebro.log"):
            try:
                tail = (logs / name).read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
            except OSError:
                continue
            out += ["", f"--- {name}", *tail]
        QGuiApplication.clipboard().setText(scrub("\n".join(out)))
        self.toast("Copiado: pegalo en un mensaje")

    @Slot(str, result=str)
    def qr(self, target: str) -> str:
        return f"{self.api.base}/api/qr.svg?target={target}"

    @Slot(float, result=str)
    def verdict(self, score: float) -> str:
        return J.verdict(score)

    @Slot(result=bool)
    def waiting(self) -> bool:
        return self.motor.waiting

    @Slot(result=int)
    def randomSong(self) -> int:
        rows = [self.view_model.idAt(i) for i in range(self.view_model.rowCount())]
        ready = [i for i in rows if self.songs_by_id[i]["status"] == "ready"]
        return random.choice(ready) if ready else -1

    @Slot("QVariant", str, int, result="QVariant")
    def autoParts(self, lines: Any, method: str, sid: int) -> list[str]:
        lines = unwrap(lines)
        if method == "chorus":
            ch = J.chorus_set(lines)
            return ["ab" if i in ch else (ln.get("part") or "a") for i, ln in enumerate(lines)]
        d = self._details.get(sid) or {}
        return J.auto_parts(lines, method, d.get("pitch"))

    @Slot(str)
    def openFolder(self, path: str) -> None:
        from PySide6.QtGui import QDesktopServices

        if self.open_files:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path or str(self.s.data_dir)))
