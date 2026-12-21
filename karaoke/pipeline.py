"""Preparar un tema, con la menor espera posible.

  elegir ─┬─ red: audio (5 s) ──► GPU: voz ventana por ventana ──► a los ~28 s de voz lista: letra + notas
          ├─ red: letra en LRCLIB (a la vez)                        = ¡YA SE PUEDE CANTAR!  (status "ready")
          ├─ red: video de fondo (a la vez, llega cuando llega)
          └─ de fondo, mientras tanto: resto de la voz, letra y notas definitivas, batería/bajo/resto, coros (done=1)

Desde la 3.4 los temas se preparan DE A UNO, de punta a punta: audio, voz, letra, notas, batería/bajo/resto, coros y
acordes; recién entonces arranca el siguiente. Así una PC justa no reparte la placa, el disco y la red entre varios
temas a la vez y cada uno sale antes. Lo que un tema busca en internet (letra, cifrado, video, portada, género) sí va
en paralelo con su propio audio. La cola se puede ordenar, pausar, cancelar y reintentar (`order`, `held`,
`hold_all`) y se guarda en cola.json. Cada etapa mira si su resultado ya existe: si se apaga la PC a mitad de camino,
al volver a abrir la app el tema sigue desde donde quedó.
"""
from __future__ import annotations

import itertools
import json
import logging
import os
import queue
import shutil
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import sonido, youtube
from .config import OUT, Settings, out_root
from .db import DB

log = logging.getLogger("karaoke.pipeline")

EARLY = 28.0  # segundos de voz separada para habilitar el tema
MARGIN = 10.0  # ventaja mínima que tiene que quedar siempre entre la separación y lo que se canta
IDLE = 180  # segundos sin trabajo para soltar la placa de video
# prioridad de cada trabajo de la GPU: menor = antes
PRIO = {"voice": 0, "lyrics": 1, "refine": 5, "backing": 8, "stems": 9}
TRIES = 4  # si un tema falla se reintenta solo 3 veces; recién al cuarto intento queda con error
NEED_DISK = 1.5  # GB libres para empezar un tema (video, pistas y lo provisorio)
WAIT = [15, 45, 90]  # segundos antes de cada reintento
STEMS = ("vocals", "drums", "bass", "other")
# Confianza de la alineación por debajo de la cual se duda de la letra de internet. Medido con 11 temas: la letra
# correcta da -0,1 a -1,4; la de otro tema, -1,6 a -5.
DOUBT = -1.5


class Stopped(Exception):
    """Pausaron, cancelaron o adelantaron otro tema mientras este se preparaba."""


def read_json(p: Path) -> Any:
    return json.loads(p.read_text(encoding="utf-8"))


def write_json(p: Path, data: Any) -> None:
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(p)


def low_priority() -> None:
    """El hilo que llama cede ante los demás: la voz de los celulares pasa por este mismo proceso y no puede esperar a
    la IA."""
    if sys.platform == "win32":
        import ctypes

        k = ctypes.windll.kernel32
        k.SetThreadPriority(ctypes.c_void_p(-2), -2)  # este hilo, prioridad mínima


def _media(d: Path, stem: str) -> Path | None:
    return next((p for p in sorted(d.glob(f"{stem}.*")) if p.suffix not in (".part", ".ytdl", ".tmp")), None)


def video_file(d: Path) -> Path | None:
    return _media(d, "video")


def audio_file(d: Path) -> Path | None:
    return _media(d, "audio")


def has_backing(stems: Path) -> bool:
    return (stems / "lead.flac").exists() and (stems / "backing.flac").exists()


def has_stems(stems: Path) -> bool:
    return all((stems / f"{s}.flac").exists() for s in STEMS)


def _swap_stems(new: Path, stems: Path) -> None:
    """Pone las pistas nuevas en el lugar de las viejas. Windows no deja pisar un archivo que se está leyendo (alguien
    lo está escuchando justo ahora): se espera un poco."""
    names = {p.name for p in new.glob("*.flac")}
    for p in stems.glob("v_k*"):
        shutil.rmtree(p, ignore_errors=True)  # las de otro tono o velocidad salen de las viejas

    def patient(fn: Callable[[], Any]) -> None:
        for k in range(40):
            try:
                return fn()
            except PermissionError:
                if k == 39:
                    raise
                time.sleep(0.5)

    for p in sorted(new.glob("*.flac")):
        patient(lambda p=p: p.replace(stems / p.name))
    for p in stems.glob("*.flac"):
        if p.name not in names:
            patient(lambda p=p: p.unlink(missing_ok=True))


def can_start(avail: float, total: float, speed: float) -> bool:
    """¿Alcanza la ventaja para cantar sin que la separación se quede atrás? speed = veces tiempo real."""
    if avail >= total:
        return True
    if avail < EARLY or speed <= 1.3:
        return False
    # cantando a velocidad normal, lo que falta separar tiene que terminar antes de que haga falta
    return (total - avail) / speed <= total - MARGIN



def _cuda_broken(e: BaseException) -> bool:
    """Errores de CUDA que dejan la placa inutilizable hasta reiniciar el proceso (no el "sin memoria" común)."""
    import torch

    if isinstance(e, torch.OutOfMemoryError):
        return False
    return type(e).__name__ == "AcceleratorError" or "CUDA error" in str(e)


def _mps_failed(e: BaseException) -> bool:
    """En la Mac: la placa de Apple no sabe hacer alguna cuenta de un modelo (PyTorch todavía no la tiene para MPS)."""
    if sys.platform != "darwin":
        return False
    text = f"{type(e).__name__} {e}".lower()
    return "mps" in text or "metal" in text

class _Draft:
    """Letra y notas provisorias de un tema que se está separando. Cada tramo nuevo de voz se escucha una sola vez."""

    OVERLAP = 2.0  # segundos que se vuelven a medir para que los tramos peguen bien

    def __init__(self, pl: "Pipeline", sid: int, song: dict, dur: float):
        self.pl, self.sid, self.song, self.dur = pl, sid, song, dur
        self.v16 = np.zeros(0, np.float32)
        self.em: np.ndarray | None = None
        self.midi: list[int] = []
        self.lines: list[dict] | None = None
        self.synced = False

    def extend(self, voice: np.ndarray, done: int) -> bool:
        from . import ctc
        from . import lyrics as L
        from .align import lines_partial
        from .ia import notas

        fut = self.pl._lyrics.get(self.sid)  # noqa: SLF001
        if not fut or not fut.done() or not fut.result():
            return False  # sin letra todavía (o la tiene que escribir la IA, y para eso hace falta todo el tema)
        try:
            if self.lines is None:
                self.lines, self.synced = L.lines_from_lrclib(fut.result())
            s, back = self.pl.s, int(self.OVERLAP * 16000)
            old = len(self.v16)
            keep = max(0, old - back) // 320 * 320  # cuadros de 20 ms
            self.v16 = sonido.mono16k(voice[:, :done])
            em = ctc.emissions(self.v16[keep:], s.models_dir, s.device)
            cut = (old - back // 2) // 320 if old else 0
            self.em = em if not old else np.concatenate([self.em[:cut], em[cut - keep // 320:]])
            midi = notas.reference(self.v16[keep:])["midi"]
            self.midi = midi if not old else self.midi[:cut] + midi[cut - keep // 320:]
            avail = len(self.v16) / 16000
            words = ctc.align_words(self.v16, [ln["text"] for ln in self.lines], s.models_dir, s.device, partial=True,
                                    em=self.em)
            out = lines_partial(self.lines, words, self.synced, avail, self.dur)
            if out is None:
                return False
            d, cand = s.song_dir(self.sid), fut.result()
            write_json(d / "lyrics.json", {"source": "lrclib-synced" if self.synced else "lrclib-plain", "language": "",
                                           "artist": self.song["artist"], "track": self.song["track"], "partial": True,
                                           "lrclib_id": cand.get("id"), "lines": out})
            write_json(d / "pitch.json", {"hop": notas.HOP_S, "midi": self.midi, "partial": True, "total": self.dur})
            return True
        except Exception:  # noqa: BLE001 - adelantarse es un extra: si no sale, el tema se habilita al terminar
            log.warning("No se pudo adelantar el tema %s: %s", self.sid, traceback.format_exc(limit=3))
            return False


class Pipeline:
    def __init__(self, settings: Settings, db: DB, notify: Callable[[dict[str, Any]], None] | None = None,
                 prefs: Any = None, singing: Callable[[], bool] | None = None):
        self.s = settings
        self.db = db
        self.notify = notify or (lambda e: None)
        self.prefs = prefs  # karaoke.prefs.Prefs (o None en las pruebas)
        self.singing = singing or (lambda: False)
        self.q: queue.PriorityQueue = queue.PriorityQueue()
        self._n = itertools.count()
        self.current: int | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._video = ThreadPoolExecutor(2, "karaoke-video", low_priority)
        self._side = ThreadPoolExecutor(4, "karaoke-side", low_priority)
        # acordes y pulso: un hilo, de a un tema; primero el que alguien está por tocar
        self._chord_q: queue.PriorityQueue = queue.PriorityQueue()
        self._chord_want: dict[int, tuple] = {}
        self._chord_thread: threading.Thread | None = None
        self._lyrics: dict[int, Any] = {}  # letra que se está buscando: Future
        self._sheets: dict[int, Any] = {}  # cifrado que se está buscando (mientras baja el audio): Future
        self._models_loaded = False
        self._started = False
        # ---- la cola de temas a preparar: de a uno, en este orden
        self.order: list[int] = []
        self.held: set[int] = set()  # pausados uno por uno
        self.hold_all = False  # toda la cola en pausa
        self.step = ""  # qué hace el tema actual (para la ventana de la cola)
        self._not_before: dict[int, float] = {}  # falló: se reintenta solo a partir de este momento
        self._stop: dict[int, str] = {}  # pedido de cortar el tema actual: "pause", "cancel" o "yield"
        self._wake = threading.Event()
        self._queue_path = settings.data_dir / "cola.json"
        try:
            saved = json.loads(self._queue_path.read_text(encoding="utf-8"))
            self._saved_order = [int(x) for x in saved.get("order", [])]
            self.held = {int(x) for x in saved.get("held", [])}
            self.hold_all = bool(saved.get("hold_all", False))
        except (OSError, ValueError, TypeError, AttributeError):
            self._saved_order = []
        self._tries_path = settings.data_dir / "reintentos.json"
        try:
            self._tries: dict[str, int] = json.loads(self._tries_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._tries = {}
        from . import align
        from .gpu import gpu
        from .ia import pesos

        self.apply_prefs()
        gpu.loaded = lambda: set(pesos.loaded()) | ({"whisper"} if align.whisper_loaded() else set())
        gpu.unloaders = {n: (lambda n=n: pesos.unload(n)) for n in ("voz", "coros", "banda", "letra")}
        gpu.unloaders["whisper"] = align.unload_whisper
        self._last_use = 0.0

    def pref(self, key: str, default: Any = None) -> Any:
        return self.prefs[key] if self.prefs is not None else default

    def apply_prefs(self) -> None:
        from .gpu import gpu

        r = str(self.pref("ai_reserve", "auto"))
        gpu.configure(float(self.s.vram_reserve_gb if r == "auto" else r), r != "auto")

    # ---- control ----
    def start(self) -> None:
        if self._started:
            return
        self._started = True
        pending = [s["id"] for s in self.db.pending_songs()]
        with self._lock:
            # el orden que tenía la cola al cerrar; los que no estaban, al final por orden de llegada
            self.order = [x for x in self._saved_order if x in pending] + [x for x in pending if x not in self._saved_order]
            self.held &= set(self.order)
        self._thread = threading.Thread(target=self._run, name="karaoke-gpu", daemon=True)
        self._thread.start()
        if self.order:
            self._side.submit(self._warm)
        self._changed()
        # los temas que ya estaban (de antes de la 3.2) se analizan de fondo, de a uno, cuando la cola está quieta
        for song in self.db.list_songs(only_ready=True):
            if song.get("done", 1) and not song.get("chords"):
                self.chords(song["id"])

    def working(self, sid: int) -> bool:
        return self.current == sid

    def enqueue(self, song_id: int, job: str = "full", first: bool = False, **kw: Any) -> None:
        """job: "full" (preparar el tema), "lyrics" (rehacer la letra), "backing" (separar coros), "stems" (separar
        todo de nuevo, con los modelos elegidos en Ajustes)."""
        if job != "full":
            self._put(job, song_id, kw)
            return
        with self._lock:
            if song_id in self.order:
                return
            if first:
                self.order.insert(1 if self.current is not None else 0, song_id)
            else:
                self.order.append(song_id)
            self._not_before.pop(song_id, None)
        song = self.db.get_song(song_id)
        if song and song.get("status") == "queued" and not song.get("stage"):
            self.db.update_song(song_id, stage="En cola")
        if self._started:
            self._side.submit(self._warm)
        self._changed()

    # ---- la cola: lo que se ve y se toca desde la ventana "Cola de preparación" ----
    def state(self) -> dict[str, Any]:
        with self._lock:
            return self._state()

    def _state(self) -> dict[str, Any]:  # con el candado tomado
        now = time.time()
        return {"type": "proc", "order": list(self.order), "held": sorted(self.held), "hold_all": self.hold_all,
                "current": self.current, "step": self.step if self.current is not None else "",
                "waits": {str(k): round(v - now) for k, v in self._not_before.items() if v > now}}

    def _changed(self) -> None:
        self._wake.set()
        with self._lock:
            st = self._state()
            try:
                write_json(self._queue_path, {"order": st["order"], "held": st["held"], "hold_all": st["hold_all"]})
            except OSError:
                log.warning("No se pudo guardar la cola")
        self.notify(st)

    def control(self, action: str, sid: int | None = None) -> None:
        """pause / resume / now / top / up / down / pause_all / resume_all (cancelar = borrar el tema: ver stop)."""
        with self._lock:
            preparing = self.current is not None and self.current in self.order
            if action == "pause_all":
                self.hold_all = True
                if preparing:
                    self._stop[self.current] = "pause"
            elif action == "resume_all":
                self.hold_all = False
                self.held.clear()
            elif sid is None or sid not in self.order:
                return
            elif action == "pause":
                self.held.add(sid)
                if self.current == sid:
                    self._stop[sid] = "pause"
            elif action == "resume":
                self.held.discard(sid)
                self._not_before.pop(sid, None)
            elif action in ("now", "top"):
                if action == "now" and self.hold_all:  # con la cola en pausa, "ahora" hace solo ese
                    self.hold_all = False
                    self.held |= {x for x in self.order if x != sid}
                self.held.discard(sid)
                self._not_before.pop(sid, None)
                self.order.remove(sid)
                if action == "now" and preparing and self.current != sid:
                    self._stop[self.current] = "yield"  # el que estaba vuelve a esperar, segundo en la fila
                    self.order.insert(0, sid)
                else:
                    self.order.insert(1 if self.current not in (None, sid) else 0, sid)
            elif action in ("up", "down"):
                i = self.order.index(sid)
                j = i + (-1 if action == "up" else 1)
                if 0 <= j < len(self.order) and self.current not in (self.order[i], self.order[j]):
                    self.order[i], self.order[j] = self.order[j], self.order[i]
        self._changed()

    def stop(self, sid: int, wait: float = 60) -> None:
        """Sacar un tema de la cola (para borrarlo): si se está preparando, se corta y se espera a que suelte todo."""
        with self._lock:
            if self.current == sid:
                self._stop[sid] = "cancel"
            elif sid in self.order:
                self.order.remove(sid)
            self.held.discard(sid)
            self._not_before.pop(sid, None)
        end = time.time() + wait
        while self.current == sid and time.time() < end:
            time.sleep(0.1)
        self._changed()

    def _check(self, sid: int) -> None:
        if self._stop.get(sid):
            raise Stopped()

    def warm(self) -> None:
        """Alguien entró a buscar un tema: se van cargando los modelos."""
        if self._started:
            self._side.submit(self._warm)

    def _put(self, job: str, sid: int, kw: dict | None = None) -> None:
        self.q.put((PRIO[job], next(self._n), job, sid, kw or {}))
        self._wake.set()

    def _warm(self) -> None:
        """Mientras baja el audio se cargan los modelos: cuando llega, la placa ya está lista."""
        try:
            from . import separate
            from .gpu import gpu

            self._models_loaded = True
            self._last_use = time.time()
            for name in ("banda" if self.s.separation == "rapida" else "voz", "letra"):
                if gpu.ensure(name, wait=0):  # precargar solo si sobra lugar: nunca a costa del margen libre
                    separate.load(self.s, name)
        except Exception:  # noqa: BLE001 - si falla acá, falla con su mensaje cuando haga falta
            log.warning("No se pudieron precargar los modelos: %s", traceback.format_exc(limit=2))

    def unload_models(self) -> None:
        """Libera la memoria de la placa de video y la RAM que usan los modelos de IA."""
        from . import align, separate

        align.unload_whisper()
        separate.unload()
        self._models_loaded = False
        log.info("Modelos de IA descargados de memoria")

    def _next_song(self, take: bool = False) -> tuple[int | None, float]:
        """El primer tema de la cola que se puede preparar ya, y cuánto falta para el próximo reintento.
        take=True: además queda como el actual (en el mismo paso, para que stop() no se cruce)."""
        now, soon = time.time(), 20.0
        with self._lock:
            if self.hold_all:
                return None, soon
            for sid in self.order:
                if sid in self.held:
                    continue
                t = self._not_before.get(sid, 0)
                if t > now:
                    soon = min(soon, t - now)
                    continue
                if take:
                    self.current = sid
                    self._stop.pop(sid, None)  # un pedido viejo (de cuando no se estaba preparando) no lo corta
                return sid, soon
        return None, soon

    def _run(self) -> None:
        low_priority()
        self._last_use = time.time()
        while True:
            # 1) los pedidos cortos sobre temas ya listos (rehacer la letra, separar coros) pasan primero
            try:
                prio, _, job, sid, kw = self.q.get_nowait()
            except queue.Empty:
                job = None
            if job:
                try:
                    if self.db.get_song(sid):
                        self._yield_to_singer()
                        self.current, self.step = sid, {"lyrics": "Letra nueva", "backing": "Coros", "stems": "Separar de nuevo"}.get(job, job)
                        self._models_loaded = True
                        from .gpu import gpu

                        gpu.job()
                        fn = {"lyrics": self.redo_lyrics, "backing": self.backing, "stems": self.redo_stems}[job]
                        self._guarded(job, sid, fn, sid, **kw)
                finally:
                    with self._lock:
                        self.current = None
                        self._stop.pop(sid, None)
                    self._last_use = time.time()
                    self.q.task_done()
                    self.notify(self.state())
                continue
            # 2) el próximo tema de la cola, de punta a punta
            sid, soon = self._next_song(take=True)
            if sid is not None:
                try:
                    self._prepare(sid)
                finally:
                    with self._lock:
                        self.current, self.step = None, ""
                        self._stop.pop(sid, None)
                    self._last_use = time.time()
                    self._changed()
                continue
            # 3) nada que hacer: se espera, y si pasa un rato se libera la placa para el video y otros programas
            self._wake.wait(timeout=max(1.0, soon))
            self._wake.clear()
            if self._models_loaded and not self.order and time.time() - self._last_use > IDLE \
                    and self.pref("unload_idle", True):
                try:
                    self.unload_models()
                except Exception:  # noqa: BLE001
                    log.exception("No se pudieron descargar los modelos")

    def _prepare(self, sid: int) -> None:
        """Un tema entero: audio, voz con letra y notas, retoques y acordes. Recién después, el siguiente."""
        if not self.db.get_song(sid):  # lo borraron mientras esperaba su turno
            with self._lock:
                if sid in self.order:
                    self.order.remove(sid)
            return
        from .gpu import gpu

        started = time.perf_counter()
        steps = [("fetch", "Bajando", self.fetch), ("voice", "Separando la voz", self.voice),
                 ("refine", "Separando los instrumentos", self.refine), ("chords", "Sacando los acordes", self._song_chords)]
        if self.pref("daw_auto", False):
            steps.append(("daw", "Guardando las pistas para DAW", self._auto_daw))
        for step, label, fn in steps:
            self.step = label
            self.notify(self.state())
            if step == "voice":
                self._models_loaded = True
                gpu.job()
            elif step == "refine":
                self._yield_to_singer()
            if not self._guarded(step, sid, fn, sid):
                return
        with self._lock:
            if sid in self.order:
                self.order.remove(sid)
            self.held.discard(sid)
        self.forget_tries(sid)
        log.info("Tema %s preparado entero en %.1f s", sid, time.perf_counter() - started)

    def _yield_to_singer(self) -> None:
        """Los retoques esperan a que termine el tema si así se eligió en Ajustes (PCs justas)."""
        while not self.pref("process_while_singing", True) and self.singing() and not self._stop.get(self.current):
            time.sleep(1)

    def _stopped(self, sid: int, why: str) -> None:
        """Se cortó el tema a pedido: lo hecho queda en el disco y sigue desde ahí cuando le toque."""
        with self._lock:
            if why == "cancel" and sid in self.order:
                self.order.remove(sid)
        if not self.db.get_song(sid):
            return
        if why == "cancel":  # lo iban a borrar; si al final sigue ahí (no se borró), que no quede "en cola" sin estarlo
            if not self.singable(sid):
                self._set(sid, status="error", error="Se canceló: tocá Reintentar", stage="Cancelado", avail=0)
            return
        if self.singable(sid):  # ya se podía cantar: falta un retoque, que sigue después
            self._set(sid, stage="En pausa" if why == "pause" else "Esperando su turno")
        else:
            self._set(sid, status="queued", error="", progress=0.0, avail=0,
                      stage="En pausa" if why == "pause" else "Esperando su turno")

    def _guarded(self, job: str, sid: int, fn: Callable, *a: Any, **kw: Any) -> bool:
        try:
            self._check(sid)
            fn(*a, **kw)
            self._check(sid)
            return True
        except Exception as e:  # noqa: BLE001
            why = self._stop.get(sid)
            if why:
                log.info("Tema %s cortado a pedido (%s) durante %s", sid, why, job)
                self._stopped(sid, why)
                return False
            if not self.db.get_song(sid):
                with self._lock:
                    if sid in self.order:
                        self.order.remove(sid)
                return False
            log.error("Falló la canción %s (%s): %s", sid, job, traceback.format_exc())
            n = self._tries.get(str(sid), 0) + 1  # intentos fallidos de este tema
            self._tries[str(sid)] = n
            self._save_tries()
            complete = self.is_complete(sid)
            broken = _cuda_broken(e)
            if _mps_failed(e) and self.s.device != "cpu":
                # se sigue con el procesador: más lento, pero sale (y no se vuelve a probar hasta abrir de nuevo)
                from .ia import pesos

                log.warning("La placa de la Mac no pudo con %s: se sigue con el procesador", job)
                self.s.device = "cpu"
                pesos.unload()
                n = self._tries[str(sid)] = n - 1
            no_disk = _disk_full(e)
            if no_disk:
                n = self._tries[str(sid)] = TRIES  # insistir no hace lugar: se avisa enseguida
            full = job not in ("lyrics", "backing", "stems")  # un paso del tema entero (no un pedido corto de letra o coros)
            if n < TRIES:
                wait = WAIT[max(1, min(n, len(WAIT))) - 1]
                if not complete:
                    self._set(sid, status="queued", error="", progress=0.0, avail=0,
                              stage=f"Falló: se reintenta solo ({n + 1} de {TRIES})")
                if full:  # sigue en la cola: mientras espera se preparan los que vienen atrás
                    self._not_before[sid] = time.time() + wait
                if broken:
                    # la placa quedó trabada (CUDA no se recupera en este proceso): la IA se reinicia (la pantalla la
                    # vuelve a prender) y retoma lo pendiente, este tema incluido
                    self.notify({"type": "notice", "text": "La placa de video se trabó: reiniciando la IA, sigue sola"})
                    threading.Timer(1.5, lambda: os._exit(3)).start()
                    return False
                log.info("Tema %s: reintento %s de %s en %s s", sid, n + 1, TRIES, wait)
                if not full:
                    threading.Timer(wait, self._retry, (job, sid, kw)).start()
                return False
            self._tries.pop(str(sid), None)
            self._save_tries()
            with self._lock:
                if sid in self.order:
                    self.order.remove(sid)
                self._not_before.pop(sid, None)
            if complete:
                # falló un retoque, pero el tema está entero: se puede cantar igual
                self._set(sid, status="ready", progress=1.0, stage="Lista", error="", avail=0, done=1)
                what = "rehacer la letra" if job == "lyrics" else "terminar de separar los instrumentos"
                self.notify({"type": "notice", "text": f"No se pudo {what}: {_friendly(e)}"})
            else:
                self._set(sid, status="error", error=_friendly(e) if no_disk else f"No se pudo después de {TRIES} intentos: {_friendly(e)}",
                          stage="Error", avail=0)
            if broken:
                threading.Timer(1.5, lambda: os._exit(3)).start()
            return False

    def _retry(self, job: str, sid: int, kw: dict) -> None:
        if self.db.get_song(sid):
            self._put(job, sid, kw)

    def _save_tries(self) -> None:
        try:
            write_json(self._tries_path, self._tries)
        except OSError:
            log.warning("No se pudieron guardar los reintentos")

    def forget_tries(self, sid: int) -> None:
        """Reintento a mano o tema terminado: vuelve a tener sus 4 intentos."""
        if self._tries.pop(str(sid), None) is not None:
            self._save_tries()

    def singable(self, sid: int) -> bool:
        """¿Ya terminó la voz (con su letra definitiva)? Se puede cantar aunque falten batería, bajo y coros."""
        d = self.s.song_dir(sid)
        stems, lyr = d / "stems", d / "lyrics.json"
        if not (has_stems(stems) or ((stems / "vocals.flac").exists() and (stems / "instrumental.flac").exists())):
            return False
        try:
            return lyr.exists() and not read_json(lyr).get("partial")
        except (OSError, ValueError):
            return False

    def is_complete(self, sid: int) -> bool:
        """¿Están todos los archivos que hacen falta para cantarlo?"""
        d = self.s.song_dir(sid)
        return has_stems(d / "stems") and (d / "lyrics.json").exists()

    # ---- estado ----
    def _set(self, sid: int, **fields: Any) -> None:
        self.db.update_song(sid, **fields)
        song = self.db.get_song(sid)
        if song:
            self.notify({"type": "song", "song": song})

    def _bump(self, sid: int, **fields: Any) -> None:
        """La letra o las notas cambiaron: la pantalla las vuelve a pedir (aunque se esté cantando)."""
        song = self.db.get_song(sid)
        if song:
            self._set(sid, rev=int(song.get("rev") or 0) + 1, **fields)

    def _say(self, sid: int, lo: float, hi: float) -> Callable[[float, str], None]:
        last = [0.0]

        def cb(frac: float, msg: str) -> None:
            self._check(sid)  # pausaron o cancelaron: se corta en el próximo aviso de avance
            now = time.time()
            if now - last[0] < 0.3 and frac < 1:
                return
            last[0] = now
            self._set(sid, progress=round(lo + (hi - lo) * max(0.0, min(1.0, frac)), 3), stage=msg)

        return cb

    # ---- 1) red ----
    def fetch(self, sid: int) -> None:
        song = self.db.get_song(sid)
        if not song:
            return
        d = self.s.song_dir(sid)
        if shutil.disk_usage(self.s.data_dir).free < NEED_DISK * 2**30:
            raise DiskFull()
        d.mkdir(parents=True, exist_ok=True)
        own_file = song["url"].startswith("file:")
        if not ((d / "meta.json").exists() and audio_file(d)):
            if own_file:
                self._import(sid, song, d)
            else:
                self._download(sid, song, d)
        elif not own_file and not video_file(d) and read_json(d / "meta.json").get("wants_video"):
            self._video.submit(self._get_video, sid, song["url"], d)  # se había cortado a la mitad

    def _import(self, sid: int, song: dict, d: Path) -> None:
        from .localfile import import_file

        src = next(iter(d.glob("source.*")), None)
        if not src:
            raise RuntimeError("Falta el archivo subido: volvé a subirlo")
        self._set(sid, status="downloading", stage="Leyendo el archivo", error="", progress=0.05)
        opts = song.get("options") or {}
        meta = import_file(src, d, song["url"][5:], opts.get("_title", ""), opts.get("_artist", ""))
        self._set(sid, **{k: meta[k] for k in ("title", "artist", "track", "duration")},
                  thumbnail=f"/media/{sid}/cover.jpg" if meta.get("has_cover") else "")
        self._find_lyrics(sid, meta["artist"], meta["track"], meta["duration"])
        self._find_sheet(sid, meta["artist"], meta["track"])
        if not song.get("genre"):
            self._side.submit(self._get_genre, sid, meta["artist"], meta["track"])
        write_json(d / "meta.json", {k: (str(v) if isinstance(v, Path) else v) for k, v in meta.items()})
        src.unlink(missing_ok=True)

    def _download(self, sid: int, song: dict, d: Path) -> None:
        say = self._say(sid, 0.02, 0.2)
        self._set(sid, status="downloading", stage="Conectando con YouTube", error="", progress=0.01)
        meta: dict[str, Any] = {}

        def on_info(info: dict[str, Any]) -> None:
            # apenas se sabe qué tema es: letra, video y portada arrancan a la vez que el audio
            meta.update(youtube.describe(info))
            now = self.db.get_song(sid) or {}
            if now.get("artist") and now.get("track"):  # ya le pusieron nombre a mano (lista armada): manda ese
                meta["artist"], meta["track"] = now["artist"], now["track"]
            self._set(sid, title=meta["title"], artist=meta["artist"], track=meta["track"],
                      duration=meta["duration"], stage="Bajando el audio", progress=0.03)
            self._find_lyrics(sid, meta["artist"], meta["track"], meta["duration"])
            self._find_sheet(sid, meta["artist"], meta["track"])
            self._video.submit(self._get_video, sid, song["url"], d)
            self._side.submit(self._get_cover, sid, meta["youtube_id"], d)
            if not now.get("genre"):
                self._side.submit(self._get_genre, sid, meta["artist"], meta["track"])

        youtube.download_audio(song["url"], d, on_info, lambda p: say(p, "Bajando el audio"))
        if not meta:
            raise RuntimeError("YouTube no dio los datos del video")
        write_json(d / "meta.json", {**meta, "wants_video": True})

    def _get_genre(self, sid: int, artist: str, track: str) -> None:
        from . import generos

        g = generos.guess(artist, track)
        if g and not (self.db.get_song(sid) or {}).get("genre"):
            self._set(sid, genre=g)

    def _get_video(self, sid: int, url: str, d: Path) -> None:
        try:
            youtube.download_video(url, d, self.s.max_height)
            if self.db.get_song(sid):
                self._set(sid)  # avisa que ya hay video
            else:
                shutil.rmtree(d, ignore_errors=True)
        except Exception as e:  # noqa: BLE001 - sin video se canta igual, con el fondo animado
            log.warning("No se pudo bajar el video de %s: %s", sid, e)

    def _get_cover(self, sid: int, vid: str, d: Path) -> None:
        if youtube.download_cover(vid, d) and self.db.get_song(sid):
            self._set(sid, thumbnail=f"/media/{sid}/cover.jpg")

    # ---- cifrado: se busca en internet mientras baja el audio y se separa (antes se buscaba al final) ----
    def _find_sheet(self, sid: int, artist: str, track: str) -> None:
        if self.pref("chords_online", True) and artist and track:
            from . import acordes

            self._sheets[sid] = self._side.submit(acordes.find_sheet, artist, track)

    def _song_chords(self, sid: int) -> None:
        """Los acordes del tema que se está preparando: con el cifrado que ya se buscó mientras tanto."""
        fut = self._sheets.pop(sid, None)
        sheet = None
        if fut is not None:
            try:
                sheet = fut.result(timeout=60)
            except Exception:  # noqa: BLE001 - se busca de nuevo (o se sacan del audio)
                fut = None
        with self._lock:
            self._chord_want.pop(sid, None)  # si estaba pedido de fondo, ya se hace acá
        if fut is not None and sheet is None:
            self._chords(sid, offline=True)  # ya se buscó y no hay cifrado: solo del audio
        else:
            self._chords(sid, sheet=sheet)

    # ---- pistas separadas para un DAW (Ableton, FL, Logic, Reaper...) ----
    def out_root(self, kind: str) -> Path:
        return out_root(self.pref("out_dir", "")) / OUT[kind]

    def daw_root(self) -> Path:
        return self.out_root("daw")

    def export_daw(self, sid: int, midi: bool = False, sampler: bool = False,
                   say: Callable[[float, str], None] | None = None) -> Path:
        from . import daw

        song = self.db.get_song(sid)
        if not song:
            raise RuntimeError("Ese tema ya no está")
        if not has_stems(self.s.song_dir(sid) / "stems"):
            raise RuntimeError("Todavía se están separando los instrumentos: probá cuando termine de prepararse")
        return daw.export(self.s.song_dir(sid), self.daw_root(), song, midi=midi, sampler=sampler, say=say)

    def export_mix(self, sid: int, mix: dict[str, Any], key: int, tempo: float, fmt: str = "mp3") -> Path:
        from . import mezcla
        from .variants import make_variant, normalize

        song = self.db.get_song(sid)
        d = self.s.song_dir(sid)
        if not song or not has_stems(d / "stems"):
            raise RuntimeError("Todavía se están separando los instrumentos: probá cuando termine de prepararse")
        key, tempo = normalize(key, tempo)
        root = self.out_root("mix")  # antes de trabajar: si el disco no está, se avisa enseguida
        folder = d / make_variant(d / "stems", key, tempo)
        return mezcla.export(folder, root, song["artist"],
                             song["track"] or song["title"], mix, key, tempo, fmt)

    def save_chord_edits(self, sid: int, ed: dict[str, Any]) -> None:
        from . import correcciones as C

        d = self.s.song_dir(sid)
        if ed:
            write_json(d / C.EDITS, ed)
        else:
            (d / C.EDITS).unlink(missing_ok=True)
        self._bump(sid, bpm=(C.load(d) or {}).get("bpm") or 0)

    def _auto_daw(self, sid: int) -> None:
        try:
            out = self.export_daw(sid, bool(self.pref("daw_midi", False)), bool(self.pref("daw_sampler", False)))
            log.info("Tema %s: pistas para DAW en %s", sid, out)
        except Exception as e:  # noqa: BLE001 - un extra: el tema queda listo igual
            log.warning("No se pudieron guardar las pistas de %s: %s", sid, e)

    # ---- letra: buscarla ----
    def _find_lyrics(self, sid: int, artist: str, track: str, duration: float) -> None:
        self._lyrics[sid] = self._side.submit(self._search_lyrics, artist, track, duration)

    def _search_lyrics(self, artist: str, track: str, duration: float) -> dict | None:
        from . import lyrics as L

        try:
            cand = L.search_lrclib(artist, track, duration)
        except Exception as e:  # noqa: BLE001 - sin internet se sigue con Whisper
            log.warning("LRCLIB falló: %s", e)
            cand = None
        if not cand:
            self._side.submit(self._warm_whisper)  # la va a tener que escribir la IA: se carga mientras se separa
        return cand

    def _warm_whisper(self) -> None:
        try:
            from .align import load_whisper
            from .gpu import gpu

            if gpu.ensure("whisper", wait=0):
                load_whisper(self.s.whisper_model, self.s.device)
        except Exception:  # noqa: BLE001
            log.warning("No se pudo precargar Whisper")

    def _found(self, sid: int, song: dict) -> dict | None:
        if sid not in self._lyrics:
            self._find_lyrics(sid, song["artist"], song["track"], song["duration"])
        return self._lyrics[sid].result(timeout=90)

    # ---- 2) GPU: lo que se espera para cantar ----
    def voice(self, sid: int) -> None:
        from . import separate

        song = self.db.get_song(sid)
        d = self.s.song_dir(sid)
        stems = d / "stems"
        started = time.perf_counter()
        voice16: np.ndarray | None = None
        if not (has_stems(stems) or ((stems / "vocals.flac").exists() and (stems / "instrumental.flac").exists())):
            self._set(sid, status="separating", stage="Preparando el audio", progress=0.2, error="", avail=0)
            mix = sonido.decode(audio_file(d))
            peak = float(np.abs(mix).max())
            if peak > 1:
                mix /= peak
            say = self._say(sid, 0.22, 0.6)
            if self.s.separation == "rapida":
                voice = separate.split_fast(self.s, mix, stems, say)
            else:
                from .gpu import gpu

                separate.load(self.s, "voz", say)
                gpu.streaming = True
                try:
                    voice, inst = separate.voice_stream(self.s, mix, d / "live", self._early(sid, song, mix.shape[1], say))
                finally:
                    gpu.streaming = False
                separate.save_voice(stems, voice, inst)
                del inst
            voice16 = sonido.mono16k(voice)
            del mix, voice
        lyr, pit = d / "lyrics.json", d / "pitch.json"
        if not lyr.exists() or read_json(lyr).get("partial"):
            if self.db.get_song(sid)["status"] != "ready":
                self._set(sid, status="lyrics", stage="Sincronizando la letra", progress=0.62)
            self.make_lyrics(sid, voice16=voice16)
        if not pit.exists() or read_json(pit).get("partial"):
            self._make_pitch(sid, voice16)
        self._lyrics.pop(sid, None)
        log.info("Tema %s: voz, letra y notas completas en %.1f s", sid, time.perf_counter() - started)
        self._set(sid, status="ready", error="", avail=0, progress=0.8, stage="Retocando el sonido")

    def _early(self, sid: int, song: dict, total: int, say: Callable[[float, str], None]):
        """Mientras se separa la voz: apenas hay ventaja se habilita el tema, y de ahí en más la letra fina y las
        notas van llegando de a tramos, siempre por delante del que canta."""
        state = {"open": False, "next": 0.0, "told": 0.0}
        dur = total / sonido.SR
        draft = _Draft(self, sid, song, dur)

        def on_audio(voice: np.ndarray, done: int, speed: float) -> None:
            self._check(sid)
            avail = done / sonido.SR
            if not state["open"]:
                say(done / total, "Separando la voz")
                if done >= total or avail < state["next"] or not can_start(avail, dur, speed):
                    return
                state["next"] = avail + 16  # si todavía no alcanza, se vuelve a probar con más voz
                if draft.extend(voice, done):
                    state["open"] = True
                    self._bump(sid, status="ready", avail=round(avail, 2), stage="Terminando de separar", error="")
                    log.info("Tema %s habilitado con %.0f s de voz (%.1fx tiempo real)", sid, avail, speed)
                return
            if avail >= state["next"] and done < total:
                state["next"] = avail + 16
                if draft.extend(voice, done):
                    self._bump(sid)
            now = time.time()
            if now - state["told"] > 0.7 or done >= total:
                state["told"] = now
                self._set(sid, avail=round(avail, 2), progress=round(0.22 + 0.4 * done / total, 3),
                          stage="Terminando de separar")

        return on_audio

    def _make_pitch(self, sid: int, voice16: np.ndarray | None = None) -> None:
        from .ia import notas

        d = self.s.song_dir(sid)
        if voice16 is None:
            lead = d / "stems" / "lead.flac"  # sin coros la referencia de notas es más limpia
            voice16 = sonido.mono16k(sonido.read(lead if lead.exists() else d / "stems" / "vocals.flac"))
        write_json(d / "pitch.json", notas.reference(voice16))
        self._bump(sid)

    # ---- 3) GPU: retoques, ya se puede cantar ----
    def refine(self, sid: int) -> None:
        from . import separate

        d = self.s.song_dir(sid)
        stems = d / "stems"
        if not has_stems(stems):
            separate.split_band(self.s, stems, self._say(sid, 0.8, 0.9))
        if self.pref("backing_vocals", False) and not has_backing(stems):
            from .gpu import NoRoom

            try:
                separate.separate_backing(self.s, stems, self._say(sid, 0.9, 0.99))
                self._make_pitch(sid)
            except NoRoom:
                # los coros aparte son un extra: sin lugar en la placa el tema queda terminado igual (sin coros
                # separados) en vez de fallar y trabar la cola
                log.info("Tema %s: sin lugar en la placa para separar los coros; queda sin coros aparte", sid)
        self._set(sid, status="ready", progress=1.0, stage="Lista", error="", avail=0, done=1)
        separate.clean_live(d)

    # ---- 4) procesador: acordes, pulso y cifrado para los músicos ----
    def chords(self, sid: int, url: str = "", offline: bool = False, urgent: bool = False) -> None:
        """Pone en la cola el análisis de acordes. url = un cifrado elegido a mano (Ultimate Guitar o LaCuerda)."""
        with self._lock:
            want = (url, offline)
            if sid in self._chord_want and self._chord_want[sid] == want and not urgent:
                return
            self._chord_want[sid] = want
            self._chord_q.put((0 if urgent or url or offline else 1, next(self._n), sid, want))
            if self._chord_thread is None:
                self._chord_thread = threading.Thread(target=self._chord_loop, name="karaoke-acordes", daemon=True)
                self._chord_thread.start()

    def _chord_loop(self) -> None:
        low_priority()
        while True:
            item = self._chord_q.get()
            prio, _, sid, want = item
            if prio and (self.current is not None or self._next_song()[0] is not None):  # sin take: solo mira
                # lo de fondo (temas viejos sin acordes) espera a que la cola de preparación esté quieta
                self._chord_q.put(item)
                time.sleep(3)
                continue
            with self._lock:
                if self._chord_want.get(sid) != want:
                    continue  # ya se hizo (o se pidió de otra forma)
            try:
                self._chords(sid, *want)
            finally:
                with self._lock:
                    if self._chord_want.get(sid) == want:
                        del self._chord_want[sid]

    def _chords(self, sid: int, url: str = "", offline: bool = False, sheet: dict | None = None) -> dict | None:
        from . import acordes, correcciones

        try:
            song = self.db.get_song(sid)
            d = self.s.song_dir(sid)
            if not song or not has_stems(d / "stems"):
                return None
            lyrics = (read_json(d / "lyrics.json") or {}).get("lines") or [] if (d / "lyrics.json").exists() else []
            if url:
                sheet = acordes.sheet_from_url(url)
                if not sheet:
                    raise RuntimeError("No se pudo leer ese cifrado")
            data = acordes.analyze(d, song["artist"], song["track"] or song["title"], lyrics, sheet,
                                   online=not offline and self.pref("chords_online", True))
            write_json(d / "acordes.json", data)
            self._bump(sid, chords="web" if data["sheet"] else "audio",
                       bpm=(correcciones.load(d) or data)["bpm"], song_key=data["key"])
            if url:
                self.notify({"type": "notice", "text": f"Acordes nuevos: {song['track'] or song['title']}"})
            return data
        except Exception as e:  # noqa: BLE001 - sin acordes se puede cantar igual
            log.warning("No se pudieron sacar los acordes de %s: %s", sid, e)
            if self.db.get_song(sid):
                self._set(sid, chords="none")
            if url:
                self.notify({"type": "notice", "text": f"No se pudieron sacar los acordes: {_friendly(e)}"})
            return None


    def backing(self, sid: int) -> None:
        from . import separate

        stems = self.s.song_dir(sid) / "stems"
        if not (stems / "vocals.flac").exists():
            raise RuntimeError("Primero tiene que terminar la separación de la voz")
        separate.separate_backing(self.s, stems, self._say(sid, 0.0, 0.98))
        self._make_pitch(sid)
        self._set(sid, status="ready", progress=1.0, stage="Lista")

    def redo_stems(self, sid: int) -> None:
        """Separa el tema de nuevo con los modelos elegidos. Las pistas que hay siguen sonando hasta que las nuevas
        están enteras: si falla o se cancela, el tema queda como estaba."""
        from . import separate
        from .gpu import NoRoom

        d = self.s.song_dir(sid)
        stems, new = d / "stems", d / "stems.nuevas"
        src = audio_file(d)
        if not src:
            raise RuntimeError("No está el audio original de este tema")
        shutil.rmtree(new, ignore_errors=True)
        try:
            mix = sonido.decode(src)
            mix /= max(1.0, float(np.abs(mix).max()))
            if self.s.separation == "rapida":
                separate.split_fast(self.s, mix, new, self._say(sid, 0.0, 0.8))
            else:
                separate.load(self.s, "voz", self._say(sid, 0.0, 0.1))
                say, n = self._say(sid, 0.1, 0.6), mix.shape[1]
                voice, inst = separate.voice_stream(self.s, mix, new / "live",
                                                    lambda _v, done, _x: say(done / n, "Separando la voz de nuevo"))
                separate.save_voice(new, voice, inst)
                del voice, inst
                separate.split_band(self.s, new, self._say(sid, 0.6, 0.8))
            if has_backing(stems) or self.pref("backing_vocals", False):
                try:
                    separate.separate_backing(self.s, new, self._say(sid, 0.8, 0.97))
                except NoRoom:
                    log.info("Tema %s: sin lugar en la placa para los coros", sid)
            shutil.rmtree(new / "live", ignore_errors=True)
            self._check(sid)
            _swap_stems(new, stems)
        finally:
            shutil.rmtree(new, ignore_errors=True)
        self._make_pitch(sid)
        self._bump(sid, status="ready", progress=1.0, stage="Lista", error="")
        self.notify({"type": "notice", "text": f"Separado de nuevo: {self.db.get_song(sid)['track'] or 'el tema'}"})

    def redo_lyrics(self, sid: int, **kw: Any) -> None:
        self._set(sid, stage="Buscando la letra de nuevo", progress=0.5)
        self.make_lyrics(sid, **kw)
        self._set(sid, status="ready", progress=1.0, stage="Lista", error="")
        self.notify({"type": "notice", "text": f"Letra nueva lista: {self.db.get_song(sid)['track']}"})

    # ---- letra definitiva ----
    def make_lyrics(self, sid: int, artist: str | None = None, track: str | None = None, text: str | None = None,
                    transcribe_only: bool = False, voice16: np.ndarray | None = None) -> dict[str, Any]:
        """Consigue la letra, la alinea con la voz y guarda lyrics.json. `text` = letra pegada a mano."""
        from . import ctc
        from . import lyrics as L
        from .align import align_lyrics, lines_from_ctc, lines_from_words, lyrics_match_ratio, transcribe

        song = self.db.get_song(sid)
        d = self.s.song_dir(sid)
        renamed = artist is not None or track is not None
        artist = artist if artist is not None else song["artist"]
        track = track if track is not None else song["track"]
        if artist != song["artist"] or track != song["track"]:
            self.db.update_song(sid, artist=artist, track=track)
        if voice16 is None:
            voice16 = sonido.mono16k(sonido.read(d / "stems" / "vocals.flac"))
        song_end = song["duration"] or len(voice16) / 16000

        lines: list[dict[str, Any]] = []
        synced, source, cand = False, "", None
        if text and text.strip():
            parsed = L.parse_lrc(text)
            if parsed:
                lines, synced, source = [ln for ln in parsed if ln["text"]], True, "manual-lrc"
            else:
                lines, source = [{"start": None, "text": t} for t in L.plain_lines(text)], "manual"
        elif not transcribe_only:
            cand = self._search_lyrics(artist, track, song_end) if renamed else self._found(sid, song)
            if cand:
                lines, synced = L.lines_from_lrclib(cand)
                source = "lrclib-synced" if synced else "lrclib-plain"

        info: dict[str, Any] = {}
        heard: tuple[list[dict[str, Any]], str] | None = None  # lo que oyó Whisper (solo si hace falta)

        def listen() -> tuple[list[dict[str, Any]], str]:
            nonlocal heard
            if heard is None:
                heard = transcribe(voice16, self.s.whisper_model, None, None, self.s.device)
            return heard

        em = None
        try:
            em = ctc.emissions(voice16, self.s.models_dir, self.s.device)
        except Exception as e:  # noqa: BLE001 - si el alineador falla, queda la sincronía con Whisper
            log.warning("El alineador falló (%s); se usa Whisper", e)

        def align(ls: list[dict[str, Any]]) -> list[dict[str, Any]] | None:
            texts = [ln["text"] for ln in ls]
            try:
                w = ctc.align_words(voice16, texts, self.s.models_dir, self.s.device, em=em)
            except ValueError:  # la letra no entra en el audio: seguro es de otro tema
                info["conf"] = -9.0
                return None
            info.update(method="ctc", conf=round(ctc.confidence(w), 2))
            return lines_from_ctc(texts, w, song_end)

        out = align(lines) if lines and em is not None else None
        if source.startswith("lrclib") and (out is None or info.get("conf", 0) < DOUBT):
            # ¿La letra de internet es de este tema? En la duda se escucha la voz y se compara.
            words, _ = listen()
            ratio = lyrics_match_ratio(lines, words)
            info["whisper_ratio"] = round(ratio, 2)
            if len(words) >= 40 and ratio < 0.35:
                log.warning("La letra de LRCLIB no es la de este tema (%.0f %%): la escribe la IA", ratio * 100)
                lines, synced, source, cand, out = [], False, "", None, None
                info = {"lrclib_rejected": True}
        language = L.guess_language(" ".join(ln["text"] for ln in lines)) if lines else ""
        if not lines:
            self._say(sid, 0.65, 0.75)(0.1, "La IA está escuchando la letra")
            words, language = listen()
            by_ear = lines_from_words(words)
            lines, source = [{"start": ln["start"], "text": ln["text"]} for ln in by_ear], "whisper"
            out = (align(lines) if lines and em is not None else None) or by_ear
        if out is None:  # hay letra, pero no se pudo alinear: se usan los tiempos de Whisper
            words, language = listen()
            out, more = align_lyrics(lines, words, synced, song_end)
            info.update(more, method="whisper")
        data = {"source": source, "language": language, "artist": artist, "track": track,
                "lrclib_id": cand.get("id") if cand else None, "align": info, "lines": out}
        write_json(d / "lyrics.json", data)
        self._bump(sid, lyrics_source=source, language=language or "", duet=0)
        return data


class DiskFull(RuntimeError):
    pass


def _disk_full(e: BaseException) -> bool:
    return isinstance(e, DiskFull) or (isinstance(e, OSError) and (e.errno == 28 or getattr(e, "winerror", 0) == 112)) \
        or "no space left on device" in str(e).lower()


def _friendly(e: Exception) -> str:
    import re

    if _disk_full(e):
        return "No queda lugar en el disco. Borrá temas o archivos que no uses y tocá Reintentar."

    msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e)).replace("ERROR: ", "").strip()
    low = msg.lower()
    if "private video" in low or "video unavailable" in low:
        return "El video es privado o no está disponible."
    if "sign in to confirm" in low and "bot" in low:
        return "YouTube está controlando que no seamos un robot. Suele pasar solo: probá de nuevo en un rato."
    if "sign in to confirm" in low:
        return "YouTube pide iniciar sesión para este video (restricción de edad o de país)."
    if "out of memory" in low:
        return "La placa de video se quedó sin memoria. Probá con el modo de separación 'rapida'."
    if "getaddrinfo" in low or "connection" in low:
        return "Sin conexión a internet."
    return msg[:300]
