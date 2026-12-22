"""Servidor web: API del catálogo, archivos de cada canción y la "sala" en tiempo real (WebSocket).

La sala es la noche de karaoke: la cola de turnos (cada turno con su modo y sus cantantes), lo que suena ahora,
la mezcla en vivo y los celulares que hacen de micrófono (mandan el sonido; la pantalla lo mezcla y pone el puntaje).

Quién puede hacer qué: la pantalla (esta PC) puede todo. Los celulares de la red pueden elegir, agregar, encolar y
manejar la reproducción, pero no borrar, editar ni cambiar ajustes.
"""
from __future__ import annotations

import asyncio
import collections
import io
import itertools
import json
import re
import logging
import shutil
import socket
import struct
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__, localfile, youtube
from .config import ROOT, Settings, settings as default_settings
from .db import AVATARS, DB
from .ia import pesos
from .pipeline import (Pipeline, _disk_full, _friendly, audio_file, has_backing, has_stems, read_json, video_file,
                       write_json)
from .prefs import Prefs

log = logging.getLogger("karaoke.server")
WEB = ROOT / "web"
MODES = {"solo", "duo", "versus", "relay"}
MAX_PLAYERS = 4
MAX_UPLOAD = 2 * 2**30
NIGHT_HOURS = 12  # si la app se cierra y se abre en la misma noche, la cola y el ranking siguen
LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}
# lo que puede hacer un celular además de mirar (método, comienzo de la ruta, final de la ruta)
PHONE_CAN = [("POST", "/api/songs", None), ("POST", "/api/upload", None), ("POST", "/api/players", None),
             ("PATCH", "/api/players/", None), ("POST", "/api/songs/", "/favorite")]
MAX_SONGS = 200  # temas de una lista
STATES = {"", "aprendiendo", "casi", "lista"}  # cómo tiene la banda un tema
# Paciencia con un cliente que no recibe: un celular sin Wi-Fi se corta (y vuelve solo); la pantalla puede tardar más
# (cargando un tema, volviendo de suspender) y no tiene a quién molestar.
PATIENCE, PATIENCE_TV = 8.0, 30.0
MAX_PENDING = 300  # mensajes sin entregar: más que eso no es una red lenta, no está
MAX_VOICE = 25  # paquetes de 10 ms: la voz que llega más tarde que eso ya no sirve
OFFLINE = re.compile(r"getaddrinfo|failed to resolve|name resolution|name or service not known|nodename nor servname|"
                     r"network is unreachable|connection (?:aborted|refused|reset|error)|timed out|urlopen error", re.I)
MEDIA_EXT = {".flac", ".mp4", ".jpg", ".json", ".m4a", ".webm", ".mp3", ".ogg", ".opus", ".wav", ".aac"}


def lan_ip() -> str:
    """IP de la PC en la red local (no manda nada a internet: solo pregunta qué interfaz usaría)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


class Room:
    """La noche de karaoke: cola de turnos, lo que suena ahora y las opciones de la sala."""

    def __init__(self, guide: float = 0.15) -> None:
        self.queue: list[dict[str, Any]] = []
        self.now: dict[str, Any] | None = None
        self.started = time.time()
        # mezcla en vivo: voz principal (guía), coros, batería, bajo, resto, volumen general
        self.options: dict[str, Any] = {"guide": guide, "backing": 1.0, "drums": 1.0, "bass": 1.0, "other": 1.0,
                                        "master": 1.0, "preset": "karaoke"}
        # Los turnos se numeran desde la hora: si el cerebro se reinicia, la pantalla no puede confundir un turno nuevo con
        # uno de antes (el que ya sonó no arranca otra vez).
        self.last_id = int(time.time())
        self.path: Path | None = None

    def load(self, path: Path, exists=lambda song_id: True) -> None:
        """Recupera la noche si la app se cerró hace poco (corte de luz, actualización...)."""
        self.path = path
        try:
            data = read_json(path)
            self.last_id = max(self.last_id, int(data.get("last_id") or 0))
            if time.time() - data["saved"] > NIGHT_HOURS * 3600:
                return
            self.started = float(data["started"])
            for q in data["queue"]:
                if exists(int(q["song_id"])):
                    self.add(q["song_id"], None, q.get("players"), q.get("mode", "solo"), q.get("from_list"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass

    def save(self) -> None:
        if not self.path:
            return
        try:
            write_json(self.path, {"saved": time.time(), "started": self.started, "last_id": self.last_id, "queue": [
                {k: q[k] for k in ("song_id", "players", "mode", "from_list")} for q in self.queue]})
        except OSError:
            log.warning("No se pudo guardar la cola")

    @staticmethod
    def _players(players: Any, player_id: Any = None) -> list[int]:
        out: list[int] = []
        for p in (players or ([player_id] if player_id else [])):
            try:
                pid = int(p)
            except (TypeError, ValueError):
                continue
            if pid not in out:
                out.append(pid)
        return out[:MAX_PLAYERS]

    def item(self, song_id: int, players: Any = None, mode: str = "solo", player_id: Any = None,
             setup: dict[str, Any] | None = None, from_list: dict[str, Any] | None = None) -> dict[str, Any]:
        """from_list: si salió de una lista, qué lugar tenía y con qué tono, velocidad y nota iba."""
        pl = self._players(players, player_id)
        mode = mode if mode in MODES else "solo"
        if len(pl) < 2 and mode != "solo":
            mode = "solo"
        self.last_id += 1
        return {"qid": self.last_id, "song_id": int(song_id), "players": pl, "player_id": pl[0] if pl else None,
                "mode": mode, "setup": setup or None, "from_list": from_list or None, "added": time.time()}

    def add(self, song_id: int, player_id: int | None = None, players: Any = None, mode: str = "solo",
            from_list: dict[str, Any] | None = None) -> dict[str, Any]:
        it = self.item(song_id, players, mode, player_id, from_list=from_list)
        self.queue.append(it)
        return it

    def remove(self, qid: int) -> None:
        self.queue = [q for q in self.queue if q["qid"] != qid]

    def move(self, qid: int, delta: int) -> None:
        i = next((k for k, q in enumerate(self.queue) if q["qid"] == qid), None)
        if i is None:
            return
        j = max(0, min(len(self.queue) - 1, i + delta))
        self.queue.insert(j, self.queue.pop(i))

    def pop_next(self, is_ready=lambda song_id: True) -> dict[str, Any] | None:
        """Saca el primer tema de la cola que ya esté listo (los que se están preparando esperan su turno)."""
        i = next((k for k, q in enumerate(self.queue) if is_ready(q["song_id"])), None)
        self.now = self.queue.pop(i) if i is not None else None
        return self.now


class Outbox:
    """Lo que hay que mandarle a un cliente, en orden, con su propia tarea que lo va entregando: un celular que se quedó
    sin Wi-Fi atrasa solo lo suyo, nunca a la pantalla ni a los demás."""

    def __init__(self, ws: WebSocket, patience: float):
        self.ws, self.patience = ws, patience
        self.items: collections.deque[tuple[Any, str | bytes]] = collections.deque()
        self.wake = asyncio.Event()

    def put(self, data: str | bytes, tag: Any = None) -> None:
        """tag: lo que se manda siempre entero (la sala, un tema). Si había uno igual sin entregar ya es viejo: se saca."""
        if isinstance(data, bytes):
            if sum(isinstance(x, bytes) for _, x in self.items) >= MAX_VOICE:
                self.items.remove(next(x for x in self.items if isinstance(x[1], bytes)))
        elif tag is not None:
            self.items = collections.deque(x for x in self.items if x[0] != tag)
        self.items.append((tag, data))
        self.wake.set()

    async def run(self) -> None:
        """Entrega hasta que el cliente no recibe más: ahí termina (o falla) y quien la llamó cierra la conexión."""
        while len(self.items) <= MAX_PENDING:
            if not self.items:
                self.wake.clear()
                await self.wake.wait()
                continue
            _, data = self.items.popleft()
            send = self.ws.send_bytes if isinstance(data, bytes) else self.ws.send_text
            await asyncio.wait_for(send(data), self.patience)


def tag_of(msg: dict[str, Any]) -> Any:
    """De estos mensajes solo sirve el último: traen todo su contenido, no un cambio."""
    kind = msg.get("type")
    if kind == "song":
        return kind, msg["song"]["id"]
    return kind if kind in ("room", "options", "proc", "settings", "lists") else None


def explain(e: Exception) -> tuple[int, str]:
    """Cualquier error, en palabras: código HTTP y texto para la pantalla."""
    if _disk_full(e) or "disk is full" in str(e).lower():
        return 507, "No queda lugar en el disco. Borrá temas o archivos que no uses y probá de nuevo."
    if isinstance(e, PermissionError):
        return 409, "Ese archivo está abierto en otro programa (o no hay permiso para guardar ahí): cerralo y probá de nuevo"
    if OFFLINE.search(str(e)):
        return 503, "Sin conexión a internet: fijate el Wi-Fi o el cable y probá de nuevo"
    if isinstance(e, RuntimeError) or type(e).__module__.startswith("yt_dlp"):  # ya vienen explicados
        return 500, _friendly(e) or "No se pudo"
    return 500, "Algo falló en el karaoke. Probá de nuevo; si sigue igual, cerrá KaraokeH y volvé a abrirlo."


def live_seconds(live: Path) -> float:
    """Duración de las pistas provisorias, si el tema se puede cantar a medio separar (0 = no hay)."""
    try:
        return int((live / "frames").read_text()) / 44100 if (live / "vocals.pcm").exists() else 0.0
    except (OSError, ValueError):
        return 0.0


def is_local(host: str | None) -> bool:
    return (host or "") in LOCAL


def for_phones(msg: dict[str, Any]) -> dict[str, Any]:
    """Lo mismo sin las carpetas de esta PC: la ruta lleva el nombre del usuario y a un celular no le sirve."""
    out = {k: v for k, v in msg.items() if k not in ("folder", "out_dir", "data_dir")}
    if isinstance(out.get("prefs"), dict):
        out["prefs"] = {k: v for k, v in out["prefs"].items() if k != "out_dir"}
    return out


def phone_allowed(method: str, path: str) -> bool:
    if method in ("GET", "HEAD", "OPTIONS"):
        return True
    for m, start, end in PHONE_CAN:
        if method == m and ((end is None and (path == start or (start.endswith("/") and path.startswith(start))))
                            or (end and path.startswith(start) and path.endswith(end))):
            return True
    return False


def same_site(headers: Any) -> bool:
    """Una página web cualquiera abierta en esta PC no puede mandarle órdenes al karaoke: el navegador dice de
    dónde viene el pedido (Origin) y tiene que ser la propia app."""
    origin = headers.get("origin")
    if not origin or origin == "null":
        return origin != "null"
    return origin.split("://", 1)[-1].lower() == (headers.get("host") or "").lower()


def _num(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        v = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return max(lo, min(hi, v)) if v == v else default  # NaN no es igual a sí mismo


def clean_song_options(opts: dict[str, Any]) -> dict[str, Any]:
    """Ajustes propios de un tema (se validan acá: llegan de la tele o del celular)."""
    out: dict[str, Any] = {}
    for k, v in (opts or {}).items():
        if k == "key":
            out[k] = int(_num(v, -6, 6, 0))
        elif k == "tempo":
            out[k] = round(_num(v, 0.5, 1.3, 1.0), 2)
        elif k == "cents":  # afinación fina, para tocar con un instrumento que no está en 440
            out[k] = round(_num(v, -50, 50, 0))
        elif k == "state" and isinstance(v, str) and v in STATES:
            out[k] = v
        elif k in ("start", "end"):
            out[k] = round(_num(v, 0, 3600, 0), 2)
        elif k == "guide":
            out[k] = round(_num(v, 0, 1.2, 0.15), 2)
        elif k == "preset" and isinstance(v, str):
            out[k] = v[:20]
        elif k == "part_names" and isinstance(v, list):
            out[k] = [str(x)[:20] for x in v[:2]]
        elif k == "capo":
            out[k] = int(_num(v, 0, 9, 0))
        elif k == "video" and isinstance(v, bool):
            out[k] = v
        elif k in ("_title", "_artist") and isinstance(v, str):
            out[k] = v[:120]
        elif k == "notes" and isinstance(v, str):  # notas del ensayo ("en el puente baja", "cejilla 3")
            out[k] = v[:600]
        elif k == "loops" and isinstance(v, list):  # partes guardadas para repetir
            out[k] = []
            for x in v[:30]:
                if isinstance(x, dict):
                    a, b = round(_num(x.get("a"), 0, 3600, 0), 2), round(_num(x.get("b"), 0, 3600, 0), 2)
                    if b > a + 0.5:
                        out[k].append({"n": " ".join(str(x.get("n") or "").split())[:30] or "Parte", "a": a, "b": b})
        elif k == "ensayo" and isinstance(v, dict):  # cómo lo dejó cada instrumento: tono, velocidad, cejilla...
            out[k] = {}
            for inst, o in list(v.items())[:8]:
                if isinstance(inst, str) and isinstance(o, dict):
                    one = clean_song_options({x: o[x] for x in ("key", "cents", "tempo", "start", "end", "capo") if x in o})
                    if isinstance(o.get("metronome"), bool):
                        one["metronome"] = o["metronome"]
                    out[k][inst[:12]] = one
    return out


def clean_list_songs(songs: Any) -> list[dict[str, Any]]:
    """Los temas de una lista, en orden. Tono y velocidad vacíos = los que tenga el tema."""
    if not isinstance(songs, list) or not all(isinstance(x, dict) for x in songs):
        raise HTTPException(400, "La lista de temas no se entiende")
    if len(songs) > MAX_SONGS:
        raise HTTPException(400, f"Una lista puede tener hasta {MAX_SONGS} temas (hay {len(songs)}): hacé dos")
    out = []
    for x in songs:
        try:
            sid = int(x.get("song_id"))
        except (TypeError, ValueError):
            raise HTTPException(400, "La lista de temas no se entiende") from None
        key, tempo = x.get("key"), x.get("tempo")
        out.append({"song_id": sid, "key": None if key is None else round(_num(key, -6, 6, 0)),
                    "tempo": None if tempo is None else round(_num(tempo, 0.5, 1.3, 1.0), 2),
                    "note": str(x.get("note") or "").strip()[:200]})
    return out


def clean_name(name: Any) -> str:
    name = " ".join(str(name or "").split())[:60].strip()
    if not name:
        raise HTTPException(400, "Ponele un nombre a la lista")
    return name


def same_lyrics(a: Any, b: Any) -> bool:
    """¿Es la misma letra con los mismos tiempos? (las partes del dueto no cuentan: la pantalla les pone las suyas)"""
    return [(x["text"], x["start"], x["end"]) for x in clean_lines(a)] == [(x["text"], x["start"], x["end"]) for x in clean_lines(b)]


def clean_lines(lines: Any) -> list[dict[str, Any]]:
    if not isinstance(lines, list) or len(lines) > 2000:
        raise ValueError("Letra inválida")
    out = []
    for ln in lines:
        text = " ".join(str(ln.get("text", "")).split())[:300]
        start, end = _num(ln.get("start"), 0, 36000, 0), _num(ln.get("end"), 0, 36000, 0)
        words = []
        for w in ln.get("words") or []:
            ws, we = _num(w.get("start"), 0, 36000, start), _num(w.get("end"), 0, 36000, start)
            words.append({"w": str(w.get("w", ""))[:80], "start": round(ws, 3), "end": round(max(ws, we), 3)})
        part = ln.get("part") or ""
        item = {"text": text, "start": round(start, 3), "end": round(max(start, end), 3), "words": words}
        if part in ("a", "b", "ab"):
            item["part"] = part
        if text:
            out.append(item)
    out.sort(key=lambda x: x["start"])
    return out


def create_app(settings: Settings | None = None, start_worker: bool = True) -> FastAPI:
    s = settings or default_settings
    s.ensure_dirs()
    db = DB(s.db_path)
    prefs = Prefs(s)
    room = Room(guide=prefs["guide_default"])
    room.load(s.data_dir / "room.json", lambda sid: db.get_song(sid) is not None)
    clients: dict[WebSocket, dict[str, Any]] = {}
    mics: dict[str, dict[str, Any]] = {}  # celulares que hacen de micrófono
    client_ids = itertools.count(1)
    boot = uuid.uuid4().hex[:8]  # si cambia, el cerebro se reinició: la pantalla sigue con lo que estaba sonando
    state: dict[str, Any] = {"loop": None, "tls": False, "knob": None}
    jobs: set[asyncio.Task] = set()

    def tell(c: dict[str, Any], msg: dict[str, Any]) -> None:
        c["out"].put(json.dumps(msg, ensure_ascii=False), tag_of(msg))

    async def broadcast(msg: dict[str, Any], role: str | None = None) -> None:
        """Lo deja en la cola de cada uno y no espera a nadie."""
        targets = [c for c in clients.values() if role is None or c.get("role") == role]
        if targets:
            tag, data, away = tag_of(msg), json.dumps(msg, ensure_ascii=False), json.dumps(for_phones(msg), ensure_ascii=False)
            for c in targets:
                c["out"].put(data if c["local"] else away, tag)
            await asyncio.sleep(0)  # que salga ya: al que está recibiendo bien le llega antes de seguir

    def notify(msg: dict[str, Any]) -> None:
        loop = state["loop"]
        if loop and not loop.is_closed():
            asyncio.run_coroutine_threadsafe(broadcast(msg), loop)

    pipeline = Pipeline(s, db, notify, prefs=prefs, singing=lambda: room.now is not None)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        state["loop"] = asyncio.get_running_loop()
        if start_worker:
            # Primero la pantalla, después la IA: PyTorch y yt-dlp son miles de archivos y en un disco mecánico
            # leerlos a la vez que arranca la app la dejaba medio minuto en negro.
            asyncio.get_running_loop().call_later(6, warm_up)
        yield

    def warm_up() -> None:
        def run() -> None:
            youtube.preload()
            pipeline.start()
            hardware()

        threading.Thread(target=run, name="karaoke-arranque", daemon=True).start()

    app = FastAPI(title="KaraokeH", version=__version__, lifespan=lifespan, openapi_url=None, docs_url=None, redoc_url=None)
    app.state.db, app.state.pipeline, app.state.room, app.state.settings = db, pipeline, room, s
    app.state.flags = state

    def room_state() -> dict[str, Any]:
        # todo junto en dos consultas: la cola puede tener una lista de 200 temas
        songs = db.get_songs({q["song_id"] for q in [*room.queue, *([room.now] if room.now else [])]})
        people = {p["id"]: p for p in db.list_players()}

        def expand(item: dict[str, Any]) -> dict[str, Any]:
            players = [people[pid] for pid in item.get("players") or [] if pid in people]
            return {**item, "song": songs.get(item["song_id"]), "players_info": players,
                    "player": players[0] if players else None}

        return {
            "type": "room",
            "boot": boot,
            "queue": [expand(q) for q in room.queue],
            "now": expand(room.now) if room.now else None,
            "options": room.options,
            "ranking": db.ranking(room.started),
            "recent": db.recent_scores(room.started, 10),
            "mics": list(mics.values()),
        }

    async def push_room() -> None:
        room.save()
        await broadcast(room_state())

    async def push_lists() -> None:
        await broadcast({"type": "lists", "lists": db.lists()})

    def need_song(sid: int) -> dict[str, Any]:
        song = db.get_song(sid)
        if not song:
            raise HTTPException(404, "No existe esa canción")
        return song

    # ---------- páginas ----------
    @app.get("/")
    def index() -> RedirectResponse:
        return RedirectResponse("/m")

    def page(name: str) -> FileResponse:
        return FileResponse(WEB / name, headers={"Cache-Control": "no-cache"})

    @app.get("/m")
    def mobile() -> FileResponse:
        return page("m.html")

    @app.get("/mic")
    def mic_page() -> FileResponse:
        return page("mic.html")

    app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")

    @app.middleware("http")
    async def guard(request, call_next):
        local = is_local(request.client.host if request.client else None)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            if not same_site(request.headers):
                return JSONResponse({"detail": "Pedido de otra página"}, status_code=403)
            if not local and not phone_allowed(request.method, request.url.path):
                return JSONResponse({"detail": "Eso se hace desde la pantalla del karaoke"}, status_code=403)
        # Las páginas se revalidan siempre: después de actualizar la app nadie se queda con una versión vieja.
        try:
            resp = await call_next(request)
        except Exception as e:  # noqa: BLE001 - lo que ningún pedido supo explicar: que la pantalla no culpe al cerebro
            log.exception("Falló %s %s", request.method, request.url.path)
            code, text = explain(e)
            return JSONResponse({"detail": text}, status_code=code)
        if request.url.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache"
        return resp

    # ---------- archivos de cada canción ----------
    @app.get("/media/{sid}/video")
    def media_video(sid: int) -> FileResponse:
        v = video_file(s.song_dir(sid))
        if not v:
            raise HTTPException(404, "Sin video")
        return FileResponse(v)

    @app.get("/media/{sid}/audio")
    def media_audio(sid: int) -> FileResponse:
        """El tema original (para escuchar un pedacito en el selector)."""
        a = audio_file(s.song_dir(sid))
        if not a or a.suffix.lower() not in MEDIA_EXT:
            raise HTTPException(404, "Sin audio")
        return FileResponse(a)

    @app.get("/media/{sid}/{name:path}")
    def media(sid: int, name: str, request: Request) -> FileResponse:
        base = s.song_dir(sid).resolve()
        p = (base / name).resolve()
        if base not in p.parents or not p.is_file() or p.suffix.lower() not in MEDIA_EXT:
            raise HTTPException(404, "No encontrado")
        if p.name == "meta.json" and not is_local(request.client.host if request.client else None):
            raise HTTPException(404, "No encontrado")  # el de un archivo propio (hasta la 3.7) lleva la ruta de esta PC
        return FileResponse(p, headers={"Cache-Control": "no-cache"} if p.suffix == ".json" else None)

    # ---------- catálogo ----------
    hw: dict[str, Any] = {}

    def hardware() -> dict[str, Any]:
        """Placa de video (se consulta una vez: importar PyTorch tarda unos segundos)."""
        if not hw:
            try:
                import torch

                ok = torch.cuda.is_available()
                hw.update(gpu=ok, gpu_name=torch.cuda.get_device_name(0) if ok else "",
                          vram_gb=round(torch.cuda.get_device_properties(0).total_memory / 2**30, 1) if ok else 0)
            except Exception:  # noqa: BLE001
                hw.update(gpu=False, gpu_name="", vram_gb=0)
        return hw

    def mic_url() -> str:
        return f"https://{lan_ip()}:{s.mic_port}/mic"

    @app.get("/api/info")
    def info(request: Request) -> dict[str, Any]:
        url = f"http://{lan_ip()}:{s.port}/m"
        out = {"version": __version__, "mobile_url": url, "mic_url": mic_url() if state["tls"] else "",
                "separation": s.separation, **hw, "processing": pipeline.current,
                "pending": pipeline.q.qsize(), "models": pesos.loaded(), "data_dir": str(s.data_dir)}
        return out if is_local(request.client.host if request.client else None) else for_phones(out)

    @app.post("/api/warm")
    def warm() -> dict[str, Any]:
        pipeline.warm()
        return {"ok": True}

    @app.get("/api/storage")
    def storage() -> dict[str, Any]:
        songs_dir = s.data_dir / "songs"
        total = sum(f.stat().st_size for f in songs_dir.rglob("*") if f.is_file()) if songs_dir.exists() else 0
        free = shutil.disk_usage(s.data_dir).free
        return {"songs_gb": round(total / 2**30, 2), "free_gb": round(free / 2**30, 1),
                "count": len(db.list_songs())}

    # ---------- ajustes ----------
    @app.get("/api/settings")
    def get_settings(request: Request) -> dict[str, Any]:
        return prefs.values if is_local(request.client.host if request.client else None) else for_phones(prefs.values)

    @app.post("/api/settings")
    async def set_settings(payload: dict = Body(...)) -> dict[str, Any]:
        try:
            values = prefs.reset() if payload.get("_reset") else prefs.update(payload)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        pipeline.apply_prefs()
        await broadcast({"type": "settings", "prefs": values})
        return values

    @app.get("/api/models")
    def list_models() -> list[dict[str, Any]]:
        """Los modelos de IA que se pueden elegir: si están bajados, cuánto pesan y cuál se usa."""
        from .ia import pesos

        return pesos.catalog(s.models_dir, {s.ai_voice, s.ai_backing, s.ai_band, "letra"})

    @app.delete("/api/models/{name}")
    def drop_model(name: str) -> dict[str, Any]:
        from .ia import pesos

        if name not in pesos.MODELS:
            raise HTTPException(404, "No existe ese modelo")
        if name in {s.ai_voice, s.ai_backing, s.ai_band, "letra"}:
            raise HTTPException(409, "Es el que se está usando: elegí otro antes de borrarlo")
        pesos.remove(s.models_dir, name)
        return {"ok": True}

    @app.post("/api/songs/{sid}/separate")
    async def separate_again(sid: int) -> dict[str, Any]:
        """Separar de nuevo un tema que ya está, con los modelos elegidos."""
        need_song(sid)
        if not pipeline.is_complete(sid):
            raise HTTPException(409, "Este tema todavía se está preparando")
        pipeline.enqueue(sid, "stems")
        return {"ok": True}

    @app.post("/api/backing/all")
    async def backing_all() -> dict[str, Any]:
        """Separa los coros en todas las canciones listas que todavía no los tienen."""
        n = 0
        for song in db.list_songs(only_ready=True):
            if not has_backing(s.song_dir(song["id"]) / "stems"):
                pipeline.enqueue(song["id"], "backing")
                n += 1
        return {"queued": n}

    @app.get("/api/qr.svg")
    def qr(target: str = "m") -> Response:
        import qrcode
        import qrcode.image.svg

        url = mic_url() if target == "mic" else f"http://{lan_ip()}:{s.port}/m"
        img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=1)
        buf = io.BytesIO()
        img.save(buf)
        return Response(buf.getvalue(), media_type="image/svg+xml")

    @app.get("/api/songs")
    def songs(q: str = "", player: int | None = None, ready: bool = False, fav: bool = False) -> list[dict]:
        return db.list_songs(q, player, ready, fav)

    @app.get("/api/songs/{sid}")
    def song(sid: int, request: Request) -> dict[str, Any]:
        stems = s.song_dir(sid) / "stems"
        have = sorted(p.stem for p in stems.glob("*.flac")) if stems.exists() else []
        v, a = video_file(s.song_dir(sid)), audio_file(s.song_dir(sid))
        out = {**need_song(sid), "stems": have, "has_video": bool(v), "folder": str(s.song_dir(sid)),
                "video": v.name if v else "", "audio": a.name if a else "",
                "live_seconds": live_seconds(s.song_dir(sid) / "live")}
        return out if is_local(request.client.host if request.client else None) else for_phones(out)

    async def add_one(url: str, title: str = "", thumbnail: str = "", player_id: Any = None,
                      queue: bool = False) -> tuple[dict[str, Any], bool]:
        yid = youtube.youtube_id(url)
        if not yid:
            raise HTTPException(400, "Ese link no parece de YouTube")
        sid, created = db.add_song(f"https://www.youtube.com/watch?v={yid}", yid, title or "")
        if thumbnail and created:
            db.update_song(sid, thumbnail=thumbnail)
        song = db.get_song(sid)
        if song["status"] == "error":
            db.update_song(sid, status="queued", error="")
        if song["status"] != "ready":
            pipeline.enqueue(sid)
        song = db.get_song(sid)
        await broadcast({"type": "song", "song": song})
        if player_id and queue:
            room.add(sid, int(player_id))
            await push_room()
        return song, created

    @app.post("/api/songs")
    async def add_song(request: Request, payload: dict = Body(...)) -> dict[str, Any]:
        """{"input": link, lista o búsqueda} -> agrega el link; si es texto devuelve resultados de YouTube."""
        text = (payload.get("input") or "").strip()
        if not text:
            raise HTTPException(400, "Pegá un link de YouTube o escribí artista y tema")
        if youtube.is_playlist(text) and not youtube.youtube_id(text):
            try:
                found = await asyncio.to_thread(youtube.playlist, text)
            except Exception as e:  # noqa: BLE001
                raise HTTPException(400, f"No se pudo leer la lista. {explain(e)[1]}") from e
            if found.get("cut") and is_local(request.client.host if request.client else None):
                n = len(found["items"])
                await broadcast({"type": "notice", "text": f"Es una lista larga{f' ({found['total']} temas)' if found['total'] > n else ''}: "
                                 f"se ven los primeros {n}"}, "tv")
            return {"playlist": found}
        if youtube.not_a_video(text):
            raise HTTPException(400, "Ese link es de un canal. Abrí el video y pegá el link de ese video.")
        if not youtube.youtube_id(text):
            if youtube.is_url(text):
                raise HTTPException(400, "Ese link no parece de YouTube")
            results = await asyncio.to_thread(youtube.search, text, int(payload.get("limit") or 8))
            return {"results": results}
        song, created = await add_one(text, payload.get("title") or "", payload.get("thumbnail") or "",
                                      payload.get("player_id"), bool(payload.get("queue")))
        return {"song": song, "created": created}

    @app.post("/api/songs/batch")
    async def add_batch(payload: dict = Body(...)) -> dict[str, Any]:
        """Varias a la vez: links o "artista - tema" (uno por renglón); de cada búsqueda se toma el primero."""
        items = [str(x).strip() for x in (payload.get("items") or []) if str(x).strip()]
        if not items:
            raise HTTPException(400, "No hay nada para agregar")
        items, left = items[:youtube.MAX_LIST], len(items) - youtube.MAX_LIST
        more = f". Faltan {left}: agregalos en otra tanda (van hasta {youtube.MAX_LIST} por vez)" if left > 0 else ""

        async def run() -> None:
            ok = 0
            for text in items:
                try:
                    if youtube.youtube_id(text):
                        await add_one(text)
                    else:
                        found = await asyncio.to_thread(youtube.search, text, 3)
                        if not found:
                            await broadcast({"type": "notice", "text": f"No encontré «{text}» en YouTube"})
                            continue
                        await add_one(found[0]["url"], found[0]["title"], found[0]["thumbnail"])
                    ok += 1
                except Exception as e:  # noqa: BLE001
                    log.warning("No se pudo agregar %s: %s", text, e)
                    await broadcast({"type": "notice", "text": f"No se pudo agregar «{text}»"})
            await broadcast({"type": "notice", "text": f"Listo: {ok} de {len(items)} temas agregados{more}"})

        job = asyncio.create_task(run())
        jobs.add(job)  # si nadie la nombra, Python la puede tirar a medio hacer
        job.add_done_callback(jobs.discard)
        return {"accepted": len(items), "left_out": max(0, left)}

    @app.post("/api/upload")
    async def upload(request: Request, name: str, title: str = "", artist: str = "", player_id: int | None = None,
                     queue: bool = False) -> dict[str, Any]:
        """Un archivo propio (mp3, wav, video del celular...). El cuerpo del pedido es el archivo tal cual."""
        ext = Path(name).suffix.lower()
        if ext not in localfile.ALLOWED:
            raise HTTPException(400, f"Ese tipo de archivo no ({ext or 'sin extensión'}). Sirven: mp3, m4a, wav, "
                                     "flac, ogg, mp4, mov, webm, mkv…")
        sid, _ = db.add_song(f"file:{Path(name).name}", None, Path(name).stem, source="file")
        opts = clean_song_options({k: v for k, v in {"_title": title, "_artist": artist}.items() if v})
        if opts:
            db.update_song(sid, options=opts)
        d = s.song_dir(sid)
        d.mkdir(parents=True, exist_ok=True)
        dst = d / f"source{ext}"
        size = 0
        try:
            with open(dst, "wb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        raise HTTPException(413, "El archivo es demasiado grande (máximo 2 GB)")
                    f.write(chunk)
            if size < 1024:
                raise HTTPException(400, "El archivo llegó vacío")
        except BaseException:
            db.delete_song(sid)
            shutil.rmtree(d, ignore_errors=True)
            raise
        db.update_song(sid, stage="En cola")
        pipeline.enqueue(sid)
        song = db.get_song(sid)
        await broadcast({"type": "song", "song": song})
        if player_id and queue:
            room.add(sid, player_id)
            await push_room()
        return {"song": song, "created": True}

    @app.post("/api/import")
    async def import_paths(payload: dict = Body(...)) -> dict[str, Any]:
        """Archivos de esta PC (la pantalla manda la ruta; solo se acepta desde acá, nunca desde un celular)."""
        added, errors = [], []
        paths = payload.get("paths") or []
        if (left := len(paths) - youtube.MAX_LIST) > 0:
            errors.append(f"Son muchos archivos: van los primeros {youtube.MAX_LIST}. Faltan {left}: agregalos en otra tanda")
        for raw in paths[:youtube.MAX_LIST]:
            src = Path(str(raw))
            ext = src.suffix.lower()
            if ext not in localfile.ALLOWED or not src.is_file():
                errors.append(f"{src.name}: ese tipo de archivo no sirve")
                continue
            sid, _ = db.add_song(f"file:{src.name}", None, src.stem, source="file")
            d = s.song_dir(sid)
            try:
                d.mkdir(parents=True, exist_ok=True)
                await asyncio.to_thread(shutil.copyfile, src, d / f"source{ext}")
            except OSError as e:
                db.delete_song(sid)
                shutil.rmtree(d, ignore_errors=True)
                errors.append(f"{src.name}: {e.strerror or e}")
                continue
            db.update_song(sid, stage="En cola")
            pipeline.enqueue(sid)
            song = db.get_song(sid)
            added.append(song)
            await broadcast({"type": "song", "song": song})
        return {"added": added, "errors": errors}

    @app.get("/api/search")
    async def yt_search(q: str) -> list[dict]:
        return await asyncio.to_thread(youtube.search, q, 8)

    async def again(sid: int, first: bool = False) -> dict[str, Any]:
        db.update_song(sid, status="queued", error="", stage="En cola")
        pipeline.forget_tries(sid)  # a mano: vuelve a tener sus 4 intentos
        pipeline.enqueue(sid, first=first)
        song = db.get_song(sid)
        await broadcast({"type": "song", "song": song})
        return song

    @app.post("/api/songs/{sid}/retry")
    async def retry(sid: int) -> dict[str, Any]:
        need_song(sid)
        return await again(sid, first=True)  # el que se reintenta a mano pasa adelante

    # ---- pistas separadas para un DAW ----
    @app.post("/api/songs/{sid}/daw")
    async def export_daw(sid: int, payload: dict = Body(default={})) -> dict[str, Any]:
        song = need_song(sid)
        name = song.get("track") or song.get("title") or ""

        def say(p: float, msg: str) -> None:
            notify({"type": "daw", "song_id": sid, "p": round(p, 3), "text": msg})

        try:
            out = await asyncio.to_thread(pipeline.export_daw, sid, bool(payload.get("midi")),
                                          bool(payload.get("sampler")), say)
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e
        notify({"type": "daw", "song_id": sid, "p": 1.0, "text": "Listo", "folder": str(out)})
        return {"folder": str(out), "track": name}

    @app.post("/api/songs/{sid}/mix")
    async def export_mix(sid: int, payload: dict = Body(default={})) -> dict[str, Any]:
        """La mezcla de las perillas, con su tono, afinación fina y velocidad, en un archivo."""
        need_song(sid)
        mix = payload.get("mix") if isinstance(payload.get("mix"), dict) else {}
        mix = {k: _num(mix.get(k, 1), 0, 1.5, 1) for k in ("guide", "backing", "drums", "bass", "other")}
        try:
            out = await asyncio.to_thread(pipeline.export_mix, sid, mix, int(_num(payload.get("key"), -6, 6, 0)),
                                          _num(payload.get("tempo"), 0.5, 1.3, 1.0), str(prefs["mix_format"]),
                                          cents=round(_num(payload.get("cents"), -50, 50, 0)))
        except RuntimeError as e:
            raise HTTPException(409, str(e)) from e
        return {"file": str(out)}

    @app.post("/api/daw/all")
    async def export_daw_all(payload: dict = Body(default={})) -> dict[str, Any]:
        ids = [x["id"] for x in db.list_songs(only_ready=True) if x.get("done", 1)]
        midi, chop = bool(payload.get("midi")), bool(payload.get("sampler"))
        try:
            folder = str(pipeline.daw_root())
        except RuntimeError as e:  # la carpeta elegida no está (disco desenchufado)
            raise HTTPException(409, str(e)) from e

        def run() -> None:
            ok = 0
            for k, sid in enumerate(ids):
                notify({"type": "daw", "song_id": sid, "p": k / max(1, len(ids)), "text": f"Tema {k + 1} de {len(ids)}"})
                try:
                    pipeline.export_daw(sid, midi, chop)
                    ok += 1
                except Exception as e:  # noqa: BLE001
                    log.warning("No se pudieron guardar las pistas de %s: %s", sid, e)
            notify({"type": "notice", "text": f"Pistas guardadas: {ok} temas en la carpeta {Path(folder).name}"})

        threading.Thread(target=run, name="karaoke-daw", daemon=True).start()
        return {"queued": len(ids), "folder": folder}

    # ---- la cola de preparación (de a un tema): verla, ordenarla, pausarla ----
    @app.get("/api/proc")
    def proc_state() -> dict[str, Any]:
        return pipeline.state()

    @app.post("/api/proc")
    async def proc_control(payload: dict = Body(...)) -> dict[str, Any]:
        action = str(payload.get("action") or "")
        if action == "retry_all":  # los que quedaron con error (se cortó internet a la noche), todos de nuevo
            for sid in sorted(x["id"] for x in db.list_songs() if x["status"] == "error"):
                await again(sid)
            return pipeline.state()
        if action not in ("pause", "resume", "now", "top", "up", "down", "pause_all", "resume_all", "drop_jobs"):
            raise HTTPException(400, "Acción desconocida")
        sid = payload.get("song_id")
        try:
            sid = int(sid) if sid is not None else None
        except (TypeError, ValueError):
            raise HTTPException(400, "Tema inválido") from None
        await asyncio.to_thread(pipeline.control, action, sid)
        return pipeline.state()

    @app.patch("/api/songs/{sid}")
    async def edit_song(sid: int, payload: dict = Body(...)) -> dict[str, Any]:
        """Editar los datos del tema y sus ajustes propios (tono, velocidad, recorte, mezcla, nombres del dueto)."""
        song = need_song(sid)
        fields: dict[str, Any] = {}
        for k in ("title", "artist", "track", "genre"):
            if k in payload:
                fields[k] = " ".join(str(payload[k]).split())[:200]
        if "options" in payload and isinstance(payload["options"], dict):
            merged = {**(song.get("options") or {}), **clean_song_options(payload["options"])}
            for k, v in payload["options"].items():
                if v is None:
                    merged.pop(k, None)  # null = volver al valor de siempre
            fields["options"] = merged
        if "lyrics_offset" in payload:
            fields["lyrics_offset"] = round(_num(payload["lyrics_offset"], -30, 30, 0), 2)
        db.update_song(sid, **fields)
        song = db.get_song(sid)
        await broadcast({"type": "song", "song": song})
        return song

    @app.delete("/api/songs/{sid}")
    async def delete(sid: int) -> dict[str, Any]:
        need_song(sid)
        await asyncio.to_thread(pipeline.stop, sid)  # si se está preparando, se corta primero
        if pipeline.working(sid):
            raise HTTPException(409, "Se está procesando; probá de nuevo en un momento")
        before = db.lists()
        db.delete_song(sid)
        shutil.rmtree(s.song_dir(sid), ignore_errors=True)
        room.queue = [q for q in room.queue if q["song_id"] != sid]
        await broadcast({"type": "deleted", "song_id": sid})
        if db.lists() != before:  # estaba en alguna lista: se fue también de ahí
            await push_lists()
        await push_room()
        return {"ok": True}

    @app.get("/api/songs/{sid}/lyrics")
    def get_lyrics(sid: int) -> dict[str, Any]:
        p = s.song_dir(sid) / "lyrics.json"
        if not p.exists():
            raise HTTPException(404, "Todavía no hay letra")
        return read_json(p)

    @app.put("/api/songs/{sid}/lyrics")
    async def save_lyrics(sid: int, payload: dict = Body(...)) -> dict[str, Any]:
        """Letra editada a mano (texto, tiempos y partes del dueto). was: los renglones como estaban al abrir el editor;
        si mientras tanto llegó otra letra (la definitiva), no se la pisa con una hecha sobre la vieja."""
        need_song(sid)
        p = s.song_dir(sid) / "lyrics.json"
        data = read_json(p) if p.exists() else {"source": "manual", "language": ""}
        if data.get("partial"):
            raise HTTPException(409, "La letra todavía se está afinando: probá en unos segundos")
        try:
            lines, was = clean_lines(payload.get("lines")), payload.get("was")
            changed = was is not None and not same_lyrics(was, data.get("lines") or [])
        except (ValueError, AttributeError, TypeError) as e:
            raise HTTPException(400, "Letra inválida") from e
        if changed:
            raise HTTPException(409, "La letra cambió mientras la editabas: cerrá el editor y abrilo de nuevo")
        data["lines"] = lines
        data["edited"] = time.time()
        p.parent.mkdir(parents=True, exist_ok=True)
        write_json(p, data)
        parts = {ln.get("part") for ln in lines}
        db.update_song(sid, duet=1 if {"a", "b"} <= parts else 0)
        song = db.get_song(sid)
        await broadcast({"type": "song", "song": song})
        return data

    @app.post("/api/songs/{sid}/lyrics")
    async def redo_lyrics(sid: int, payload: dict = Body(...)) -> dict[str, Any]:
        """Volver a buscar la letra con otro artista/tema, pegar una letra a mano o transcribir con Whisper."""
        song = need_song(sid)
        if not (s.song_dir(sid) / "stems" / "vocals.flac").exists():
            raise HTTPException(409, "Primero tiene que terminar la separación")
        pipeline.enqueue(sid, "lyrics", artist=payload.get("artist", song["artist"]),
                         track=payload.get("track", song["track"]), text=payload.get("text"),
                         transcribe_only=bool(payload.get("transcribe_only")))
        return {"ok": True}  # la corrección de tiempo de la letra vuelve a cero recién cuando llega la nueva

    @app.post("/api/songs/{sid}/backing")
    async def backing(sid: int) -> dict[str, Any]:
        need_song(sid)
        if not (s.song_dir(sid) / "stems" / "vocals.flac").exists():
            raise HTTPException(409, "Primero tiene que terminar la separación")
        pipeline.enqueue(sid, "backing")
        return {"ok": True}

    @app.post("/api/songs/{sid}/chords")
    async def chords(sid: int, payload: dict = Body(default={})) -> dict[str, Any]:
        """Volver a sacar los acordes: con otro cifrado (url), o solo del audio (offline)."""
        need_song(sid)
        if not has_stems(s.song_dir(sid) / "stems"):
            raise HTTPException(409, "Los acordes se sacan cuando termina de separarse la banda")
        url = str(payload.get("url") or "").strip()
        if url and not re.match(r"^https://([a-z]+\.)?(ultimate-guitar\.com|lacuerda\.net)/", url):
            raise HTTPException(400, "Por ahora se pueden usar cifrados de Ultimate Guitar o de LaCuerda")
        pipeline.chords(sid, url=url, offline=bool(payload.get("offline")), urgent=bool(payload.get("urgent")))
        return {"ok": True}

    @app.put("/api/songs/{sid}/chords/edits")
    async def chord_edits(sid: int, payload: dict = Body(default={})) -> dict[str, Any]:
        """Lo que corrigió el músico: compás, dónde va el 1, pulso y acordes. Vacío = como estaba."""
        from . import correcciones as C

        need_song(sid)
        d = s.song_dir(sid)
        if not (d / "acordes.json").exists():
            raise HTTPException(409, "Este tema todavía no tiene acordes")
        clean = C.clean_edits(payload)
        await asyncio.to_thread(pipeline.save_chord_edits, sid, clean)
        return clean

    @app.post("/api/chords/all")
    async def chords_all() -> dict[str, Any]:
        n = 0
        for song in db.list_songs(only_ready=True):
            if song.get("done", 1) and has_stems(s.song_dir(song["id"]) / "stems"):
                pipeline.chords(song["id"])
                n += 1
        return {"queued": n}

    @app.get("/api/songs/{sid}/chords/options")
    async def chord_options(sid: int) -> list[dict]:
        """Otras versiones del cifrado para elegir."""
        from . import acordes

        song = need_song(sid)
        try:
            return (await asyncio.to_thread(acordes.search_ug, song["artist"], song["track"] or song["title"]))[:8]
        except Exception as e:  # noqa: BLE001
            raise HTTPException(503, "No se pudo buscar en internet") from e

    @app.get("/api/songs/{sid}/pitch")
    def get_pitch(sid: int) -> dict[str, Any]:
        p = s.song_dir(sid) / "pitch.json"
        if not p.exists():
            raise HTTPException(404, "Todavía no hay afinación")
        return read_json(p)

    @app.post("/api/songs/{sid}/offset")
    async def set_offset(sid: int, payload: dict = Body(...)) -> dict[str, Any]:
        need_song(sid)
        db.update_song(sid, lyrics_offset=round(_num(payload.get("offset", 0), -30, 30, 0), 2))
        return db.get_song(sid)

    @app.post("/api/songs/{sid}/favorite")
    async def favorite(sid: int, payload: dict = Body(...)) -> dict[str, Any]:
        need_song(sid)
        if payload.get("player_id"):
            db.set_favorite(int(payload["player_id"]), sid, bool(payload.get("on", True)))
        else:
            db.update_song(sid, favorite=1 if payload.get("on", True) else 0)
        song = db.get_song(sid)
        await broadcast({"type": "song", "song": song})
        return song

    @app.post("/api/songs/{sid}/played")
    def played(sid: int) -> dict[str, Any]:
        db.mark_played(sid)
        return {"ok": True}

    @app.post("/api/songs/{sid}/practice")
    async def add_practice(sid: int, payload: dict = Body(...)) -> dict[str, Any]:
        """Un rato de ensayo que se suma al día de hoy."""
        need_song(sid)
        secs = _num(payload.get("seconds"), 0, 14400, 0)
        if secs > 0:
            db.add_practice(sid, secs, str(payload.get("instrument") or "")[:12],
                            round(_num(payload.get("tempo"), 0.5, 1.3, 1.0), 2))
        song = db.get_song(sid)
        await broadcast({"type": "song", "song": song})
        return song

    @app.get("/api/practice")
    def practice(days: int = 30) -> dict[str, Any]:
        return db.practice(max(1, min(3650, days)))

    # ---------- listas de temas (un ensayo, un show, una fiesta) ----------
    def need_list(lid: int) -> dict[str, Any]:
        one = db.get_list(lid)
        if not one:
            raise HTTPException(404, "Esa lista ya no existe")
        return one

    @app.get("/api/lists")
    def lists() -> list[dict[str, Any]]:
        return db.lists()

    @app.post("/api/lists")
    async def add_list(payload: dict = Body(...)) -> dict[str, Any]:
        one = db.add_list(clean_name(payload.get("name")), clean_list_songs(payload.get("songs") or []))
        await push_lists()
        return one

    @app.patch("/api/lists/{lid}")
    async def edit_list(lid: int, payload: dict = Body(...)) -> dict[str, Any]:
        need_list(lid)
        one = db.update_list(lid, clean_name(payload["name"]) if "name" in payload else None,
                             clean_list_songs(payload["songs"]) if "songs" in payload else None)
        await push_lists()
        return one

    @app.delete("/api/lists/{lid}")
    async def delete_list(lid: int) -> dict[str, Any]:
        need_list(lid)
        db.delete_list(lid)
        await push_lists()
        return {"ok": True}

    @app.post("/api/lists/{lid}/queue")
    async def queue_list(lid: int, payload: dict = Body(default={})) -> dict[str, Any]:
        """La lista (o desde un tema en adelante) a la cola de turnos, en orden."""
        songs = need_list(lid)["songs"]
        start = int(_num(payload.get("from"), 0, len(songs), 0))
        for pos, x in enumerate(songs[start:], start):
            room.add(x["song_id"], from_list={"id": lid, "pos": pos, "key": x["key"], "tempo": x["tempo"], "note": x["note"]})
        await push_room()
        return {"queued": len(songs) - start}

    @app.get("/api/songs/{sid}/scores")
    def song_scores(sid: int) -> list[dict]:
        return db.song_scores(sid, 10)

    # ---------- jugadores y puntajes ----------
    @app.get("/api/players")
    def players() -> list[dict]:
        return db.list_players()

    @app.get("/api/avatars")
    def avatars() -> list[str]:
        return AVATARS

    @app.post("/api/players")
    def add_player(payload: dict = Body(...)) -> dict[str, Any]:
        try:
            return db.get_or_create_player(payload.get("name", ""))
        except ValueError as e:
            raise HTTPException(400, str(e)) from e

    @app.patch("/api/players/{pid}")
    async def edit_player(pid: int, payload: dict = Body(...)) -> dict[str, Any]:
        if not db.get_player(pid):
            raise HTTPException(404, "No existe ese jugador")
        try:
            p = db.update_player(pid, **{k: v for k, v in payload.items() if k in ("name", "avatar", "color")})
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        await push_room()
        return p

    @app.delete("/api/players/{pid}")
    async def delete_player(pid: int) -> dict[str, Any]:
        db.delete_player(pid)
        await push_room()
        return {"ok": True}

    @app.post("/api/scores")
    async def add_score(payload: dict = Body(...)) -> dict[str, Any]:
        """Un puntaje ({song_id, player_id, score}) o los de una actuación ({song_id, mode, results: [...]})."""
        sid = int(payload["song_id"])
        need_song(sid)
        before = db.best_score(sid)
        mode = payload.get("mode") if payload.get("mode") in MODES else "solo"
        results = payload.get("results")
        if not isinstance(results, list):
            results = [{"player_id": payload.get("player_id"), "score": payload.get("score", 0),
                        "difficulty": payload.get("difficulty", "normal")}]
        perf = uuid.uuid4().hex[:12]
        ids = []
        for r in results[:MAX_PLAYERS]:
            pid = r.get("player_id")
            details = r.get("details") if isinstance(r.get("details"), dict) else {}
            ids.append(db.add_score(sid, int(pid) if pid else None, int(_num(r.get("score"), 0, 10000, 0)), mode,
                                    str(r.get("difficulty") or "normal")[:12], perf,
                                    {k: v for k, v in details.items() if isinstance(v, (int, float, str))}))
        await push_room()
        return {"ok": True, "ids": ids, "best_before": before}

    @app.get("/api/ranking")
    def ranking(all_time: bool = False) -> list[dict]:
        return db.ranking(0 if all_time else room.started)

    @app.get("/api/recent")
    def recent(all_time: bool = False, limit: int = 30) -> list[dict]:
        return db.recent_scores(0 if all_time else room.started, max(1, min(200, limit)))

    # ---------- sala en tiempo real ----------
    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket) -> None:
        if not same_site(ws.headers):
            await ws.close(code=4403)
            return
        await ws.accept()
        local = is_local(ws.client.host if ws.client else None)
        out = Outbox(ws, PATIENCE_TV if local else PATIENCE)
        clients[ws] = {"role": "phone", "cid": next(client_ids), "local": local, "out": out}
        tell(clients[ws], room_state())
        # termina cuando el cliente se va o cuando deja de recibir: en los dos casos hay que sacarlo de la sala
        tasks = [asyncio.create_task(listen(ws)), asyncio.create_task(out.run())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            c = clients.pop(ws)
            for x in tasks:
                x.cancel()
                x.add_done_callback(lambda f: f.cancelled() or f.exception())  # se fue: no hay nada que anotar
            if c.get("mic") and mics.pop(c["mic"], None):
                await push_room()

    async def listen(ws: WebSocket) -> None:
        while (raw := await ws.receive())["type"] != "websocket.disconnect":
            if raw.get("bytes"):
                voice(ws, raw["bytes"])
                continue
            try:
                msg = json.loads(raw.get("text") or "")
                if isinstance(msg, dict):
                    await handle(ws, msg)
            except Exception as e:  # noqa: BLE001 - un mensaje mal armado no puede dejar a ese celular sin conexión
                log.warning("Mensaje inválido de la sala: %r", e)

    def voice(ws: WebSocket, pcm: bytes) -> None:
        """Sonido de un celular-micrófono: uint32 frecuencia + muestras int16. Va tal cual a la pantalla, con el
        número de micrófono adelante."""
        mic = clients[ws].get("mic")
        if not mic or not 8 < len(pcm) <= 16384:
            return
        data = struct.pack("<I", int(mic[1:])) + pcm
        for c in clients.values():
            if c["role"] == "tv":
                c["out"].put(data)

    async def handle(ws: WebSocket, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        c = clients[ws]
        if kind == "hello":
            role = msg.get("role")
            if role == "tv" and not c.get("local"):
                return  # la pantalla es esta PC: nadie de la red puede hacerse pasar por ella y recibir las voces
            if role in ("tv", "phone"):
                c["role"] = role
            elif role == "mic":
                p = db.get_player(int(msg.get("player_id") or 0))
                if not p:
                    tell(c, {"type": "error", "text": "Elegí tu nombre primero"})
                    return
                # el número es el del jugador: si el celular se reconecta a mitad de un tema sigue siendo el mismo
                # micrófono y la voz vuelve sola
                mid = f"m{p['id']}"
                if c.get("mic") not in (None, mid):
                    mics.pop(c["mic"], None)  # en este celular ahora canta otro
                for v in clients.values():
                    if v is not c and v.get("mic") == mid:  # abrió otro celular (o el anterior se colgó): queda el último
                        v.pop("mic")
                        tell(v, {"type": "error", "text": "Tu micrófono pasó a otro celular"})
                c.update(role="mic", mic=mid)
                mics[mid] = {"id": mid, "player_id": p["id"], "name": p["name"], "color": p["color"],
                             "avatar": p.get("avatar", "")}
                tell(c, {"type": "mic_ok", "id": mid, "player": p})
                await push_room()
            return
        if kind in ("to_mic", "play_now", "new_night") and c.get("role") != "tv":
            return
        if kind == "to_mic":  # la tele le avisa algo a un celular-micrófono (le toca cantar, puntaje...)
            for v in clients.values():
                if v.get("mic") and msg.get("id") in (None, v["mic"]):
                    tell(v, {**(msg.get("data") or {}), "type": "tv"})
            return
        if kind == "enqueue":
            need_song(int(msg["song_id"]))
            room.add(int(msg["song_id"]), msg.get("player_id"), msg.get("players"), msg.get("mode", "solo"))
            if msg.get("first"):
                room.queue.insert(0, room.queue.pop())
        elif kind == "play":  # desde el celular: "cantar ahora". Si no suena nada arranca ya; si no, va primera en la cola
            song = need_song(int(msg["song_id"]))
            it = room.item(song["id"], msg.get("players"), msg.get("mode", "solo"), msg.get("player_id"))
            # va primera en la cola y la tele la arranca sola (con el aviso de 5 s) cuando está en Temas: así nunca
            # interrumpe a alguien que está eligiendo, en Ajustes o viendo el puntaje
            room.queue.insert(0, it)
            text = ("Queda primera: arranca cuando termine el tema que suena" if room.now else
                    "Se está preparando: arranca apenas esté lista" if song["status"] != "ready" else
                    "Va primera: arranca en la tele en unos segundos")
            tell(c, {"type": "notice", "text": text})
        elif kind == "clear":
            room.queue = []
        elif kind == "dequeue":
            room.remove(int(msg["qid"]))
        elif kind == "move":
            room.move(int(msg["qid"]), int(msg.get("delta", -1)))
        elif kind == "next":
            room.pop_next(lambda sid: (db.get_song(sid) or {}).get("status") == "ready")
        elif kind == "play_now":  # la tele arranca un tema directo (sin pasar por la cola)
            need_song(int(msg["song_id"]))
            room.now = room.item(int(msg["song_id"]), msg.get("players"), msg.get("mode", "solo"),
                                 msg.get("player_id"), msg.get("setup"))
        elif kind == "stop":
            room.now = None
        elif kind == "options":
            for k, v in (msg.get("options") or {}).items():
                if k in room.options:
                    room.options[k] = str(v)[:20] if k == "preset" else _num(v, 0, 1.5, room.options[k])
            # Al mover una perilla llegan decenas por segundo: va solo la mezcla, y la sala entera una vez, al quedarse
            # quieta (sin escribir en el disco).
            await broadcast({"type": "options", "options": room.options})
            if state["knob"]:
                state["knob"].cancel()
            state["knob"] = asyncio.get_running_loop().call_later(0.4, lambda: notify(room_state()))
            return
        elif kind == "control":  # pausa, saltar, adelantar: lo ejecuta la tele
            await broadcast({"type": "control", "action": msg.get("action"), "value": msg.get("value")})
            return
        elif kind == "new_night":
            room.started = time.time()
        else:
            return
        await push_room()

    return app
