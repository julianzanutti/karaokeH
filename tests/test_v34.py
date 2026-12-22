"""Pruebas de la 3.4: la cola de preparación de a un tema (pausar, adelantar, cancelar, reintentar, que se guarde),
los ajustes de ensayo por instrumento y las pistas para DAW (MIDI y relleno hasta el compás 2)."""
from __future__ import annotations

import struct
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

STEPS = ("fetch", "voice", "refine", "chords")


@pytest.fixture(autouse=True)
def _no_torch(monkeypatch):
    """Sin importar torch en cada falla (tarda segundos y vuelve lentas, y a veces vencidas, las pruebas)."""
    import karaoke.pipeline as P

    monkeypatch.setattr(P, "_cuda_broken", lambda e: False)


def until(cond, t: float = 15.0) -> bool:
    end = time.time() + t
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


class Rig:
    """Una cola de verdad (DB real en una carpeta temporal) con los pasos de cada tema reemplazados: sin red ni placa."""

    def __init__(self, tmp_path: Path, n: int = 3, pipeline=None):
        import karaoke.pipeline as P
        from karaoke.config import Settings
        from karaoke.db import DB

        self.s = Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m")
        self.s.ensure_dirs()
        self.db = pipeline.db if pipeline else DB(self.s.db_path)
        if pipeline is None:
            self.ids = [self.db.add_song(f"https://www.youtube.com/watch?v=x{i}", f"x{i}")[0] for i in range(n)]
        self.log: list[tuple[int, str]] = []
        self.behave: dict[tuple[int, str], object] = {}  # (tema, paso) -> función que corre dentro del paso
        self.notes: list[dict] = []
        self.pl = P.Pipeline(self.s, self.db, notify=self.notes.append)
        self.pl._warm = lambda: None  # no cargar modelos
        for step in STEPS:
            fn = self._step(step)
            if step == "chords":
                self.pl._song_chords = fn
            else:
                setattr(self.pl, step, fn)

    def _step(self, step: str):
        def fn(sid: int) -> None:
            self.log.append((sid, step))
            b = self.behave.get((sid, step))
            if b:
                b(sid)
        return fn

    def done(self, sid: int) -> bool:
        return (sid, "chords") in self.log and sid not in self.pl.order and self.pl.current != sid

    def idle(self) -> bool:
        return not self.pl.order and self.pl.current is None

    def first(self, sid: int, step: str) -> int:
        return self.log.index((sid, step))

    def last(self, sid: int, step: str) -> int:
        return len(self.log) - 1 - self.log[::-1].index((sid, step))


def once(fn):
    """La primera vez hace fn; las siguientes, nada."""
    state = {"n": 0}

    def wrap(sid):
        state["n"] += 1
        if state["n"] == 1:
            fn(sid)
    return wrap


def test_one_song_at_a_time_end_to_end(tmp_path):
    r = Rig(tmp_path, 3)
    a, b, c = r.ids
    r.behave[(a, "voice")] = lambda sid: time.sleep(0.3)  # si el 2 se pudiera colar, lo haría acá
    r.pl.start()
    assert until(r.idle)
    assert r.log == [(sid, st) for sid in (a, b, c) for st in STEPS]
    assert r.pl.state()["order"] == []


def test_pause_current_song_moves_on(tmp_path):
    r = Rig(tmp_path, 3)
    a, b, c = r.ids

    def pause(sid):
        r.pl.control("pause", sid)
        r.pl._check(sid)  # lo que hacen los avisos de avance: corta acá

    r.behave[(a, "voice")] = once(pause)
    r.pl.start()
    assert until(lambda: r.done(b) and r.done(c))
    assert a in r.pl.order and a in r.pl.held and (a, "refine") not in r.log
    song = r.db.get_song(a)
    assert song["status"] == "queued" and song["stage"] == "En pausa"
    assert a not in r.pl._stop  # el pedido de corte no queda colgado
    r.pl.control("resume", a)
    assert until(lambda: r.done(a))
    assert r.idle() and r.pl.held == set()


def test_now_puts_another_song_first(tmp_path):
    r = Rig(tmp_path, 3)
    a, b, c = r.ids
    started = threading.Event()

    def slow(sid):
        started.set()
        for _ in range(500):
            r.pl._check(sid)
            time.sleep(0.01)

    r.behave[(a, "voice")] = once(slow)
    r.pl.start()
    assert started.wait(5)
    r.pl.control("now", c)
    assert until(r.idle)
    # el 3 entero, después el 1 (que vuelve desde donde quedó) y recién después el 2
    assert r.last(c, "chords") < r.last(a, "fetch")
    assert r.last(a, "chords") < r.first(b, "fetch")
    assert r.log.count((a, "voice")) == 2


def test_stop_cancels_current_and_waiting(tmp_path):
    r = Rig(tmp_path, 3)
    a, b, c = r.ids
    started = threading.Event()

    def slow(sid):
        started.set()
        for _ in range(1000):
            r.pl._check(sid)
            time.sleep(0.01)

    r.behave[(a, "voice")] = slow
    r.pl.start()
    assert started.wait(5)
    r.pl.stop(c)  # uno que esperaba: sale sin arrancar
    t = time.time()
    r.pl.stop(a)  # el actual: se corta y stop() espera a que suelte
    assert time.time() - t < 5 and r.pl.current != a
    assert a not in r.pl.order
    assert until(lambda: r.done(b))
    assert (a, "refine") not in r.log and not any(sid == c for sid, _ in r.log)
    assert r.idle()
    # si no se llegó a borrar, no queda "en cola" sin estar en la cola
    assert r.db.get_song(a)["status"] == "error"


def test_failure_waits_and_the_next_ones_go_on(tmp_path, monkeypatch):
    import karaoke.pipeline as P

    monkeypatch.setattr(P, "WAIT", [0.6, 0.6, 0.6])
    r = Rig(tmp_path, 2)
    a, b = r.ids

    def boom(sid):
        raise RuntimeError("se cortó internet")

    r.behave[(a, "fetch")] = once(boom)
    r.pl.start()
    assert until(lambda: (a, "fetch") in r.log and r.pl.current != a)
    waits = r.pl.state()["waits"]
    assert str(a) in waits or (b, "fetch") in r.log
    assert until(lambda: r.done(a) and r.done(b))
    assert r.first(b, "fetch") < r.last(a, "fetch")  # mientras el 1 esperaba su reintento se preparó el 2
    assert str(a) not in r.pl._tries  # terminado: vuelve a tener sus 4 intentos


def test_final_failure_is_an_error(tmp_path, monkeypatch):
    import karaoke.pipeline as P

    monkeypatch.setattr(P, "WAIT", [0.01, 0.01, 0.01])
    r = Rig(tmp_path, 2)
    a, b = r.ids

    def boom(sid):
        raise RuntimeError("no anduvo")

    r.behave[(a, "voice")] = boom
    r.pl.start()
    assert until(lambda: r.db.get_song(a)["status"] == "error" and r.done(b), 20)
    assert r.log.count((a, "voice")) == P.TRIES
    assert a not in r.pl.order and a not in r.pl._not_before
    assert "4 intentos" in r.db.get_song(a)["error"]


def test_failed_chords_step_does_not_crash(tmp_path, monkeypatch):
    """Un paso que no es de la cola corta (acordes) falla: espera en la cola, no un KeyError en un timer."""
    import karaoke.pipeline as P

    monkeypatch.setattr(P, "WAIT", [0.01, 0.01, 0.01])
    r = Rig(tmp_path, 1)
    (a,) = r.ids

    def boom(sid):
        raise RuntimeError("raro")

    r.behave[(a, "chords")] = once(boom)
    r.pl.start()
    assert until(lambda: r.log.count((a, "chords")) == 2 and r.idle())


def test_queue_survives_a_restart(tmp_path):
    r = Rig(tmp_path, 3)
    a, b, c = r.ids
    r.pl.order = [c, a, b]
    r.pl.held = {a}
    r.pl._changed()
    assert (tmp_path / "lib" / "cola.json").exists()
    st = r.pl.state()
    assert set(st) == {"type", "order", "held", "hold_all", "current", "step", "waits", "jobs"}
    assert st["type"] == "proc" and st["order"] == [c, a, b] and st["held"] == [a] and st["current"] is None
    assert r.notes and r.notes[-1]["type"] == "proc"

    r2 = Rig(tmp_path, pipeline=r.pl)  # otra vez la app abierta: misma base, Pipeline nuevo
    r2.pl.start()
    assert until(lambda: r2.done(c) and r2.done(b))
    assert [sid for sid, st in r2.log if st == "fetch"] == [c, b]
    assert r2.pl.order == [a] and r2.pl.held == {a}
    r2.pl.control("pause_all")
    r3 = Rig(tmp_path, pipeline=r.pl)
    assert r3.pl.hold_all


def test_pause_all_and_resume_all(tmp_path):
    r = Rig(tmp_path, 2)
    a, b = r.ids
    r.pl.control("pause_all")
    r.pl.start()
    time.sleep(0.4)
    assert r.log == [] and r.pl.order == [a, b]
    r.pl.control("resume_all")
    assert until(r.idle)


def test_reorder_up_down_top(tmp_path):
    r = Rig(tmp_path, 3)
    a, b, c = r.ids
    r.pl.order = [a, b, c]
    r.pl.control("down", a)
    assert r.pl.order == [b, a, c]
    r.pl.control("up", c)
    assert r.pl.order == [b, c, a]
    r.pl.control("top", a)
    assert r.pl.order == [a, b, c]
    r.pl.control("pause", 999)  # uno que no está: no hace nada
    assert r.pl.order == [a, b, c] and not r.pl.held


def test_proc_api(tmp_path):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.server import create_app

    app = create_app(Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "models"), start_worker=False)
    with TestClient(app) as c:
        sid = c.post("/api/songs", json={"input": "https://youtu.be/T_FkEw27XJ0"}).json()["song"]["id"]
        st = c.get("/api/proc").json()
        assert st["type"] == "proc" and sid in st["order"]
        assert c.post("/api/proc", json={"action": "pause", "song_id": sid}).json()["held"] == [sid]
        assert c.post("/api/proc", json={"action": "explotar"}).status_code == 400
        assert c.post("/api/proc", json={"action": "pause", "song_id": "x"}).status_code == 400
        assert c.delete(f"/api/songs/{sid}").status_code == 200
        assert sid not in c.get("/api/proc").json()["order"]


# ---------------------------------------------------------------- ensayo
def test_rehearsal_options_are_cleaned():
    from karaoke.server import clean_song_options

    out = clean_song_options({"notes": "en el puente baja " * 100, "ensayo": {
        "guitarra": {"key": 9, "tempo": 0.87, "capo": 3, "start": 12.345, "end": 40, "metronome": True, "raro": 1},
        "batería-con-nombre-largo": {"tempo": "x"}, "bajo": "no", 5: {"key": 1}}})
    assert len(out["notes"]) == 600
    g = out["ensayo"]["guitarra"]
    assert g == {"key": 6, "tempo": 0.87, "capo": 3, "start": 12.35, "end": 40, "metronome": True}
    assert "batería-con-" in out["ensayo"] and out["ensayo"]["batería-con-"] == {"tempo": 1.0}
    assert set(out["ensayo"]) == {"guitarra", "batería-con-"}
    assert "notes" not in clean_song_options({"notes": 3}) and "ensayo" not in clean_song_options({"ensayo": []})


# ---------------------------------------------------------------- DAW
def _chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    out, i = [], 0
    while i < len(data):
        kind, size = data[i:i + 4], struct.unpack(">I", data[i + 4:i + 8])[0]
        out.append((kind, data[i + 8:i + 8 + size]))
        i += 8 + size
    return out


def test_midi_file_parses(tmp_path):
    from karaoke import daw

    clock = daw.Clock(100, 0.7)
    tempo = clock.tempo_track("Artista - Tema")
    notes = daw.Track("Melodía", 0, 53)
    for k in range(20):
        notes.note(clock.tick(k * 0.5), clock.tick(k * 0.5 + 0.4), 60 + k % 12)
    notes.meta(clock.tick(1.0), 0x05, "canción ")
    p = tmp_path / "t.mid"
    daw.write_midi(p, [tempo, notes])
    ch = _chunks(p.read_bytes())
    assert ch[0][0] == b"MThd"
    fmt, ntracks, ppq = struct.unpack(">HHH", ch[0][1])
    assert (fmt, ntracks, ppq) == (1, 2, daw.PPQ)
    assert [k for k, _ in ch[1:]] == [b"MTrk", b"MTrk"]
    assert all(body.endswith(b"\x00\xff\x2f\x00") for _, body in ch[1:])  # fin de pista
    assert notes.notes == 20
    assert b"\xff\x51\x03" in ch[1][1]  # tempo


@pytest.mark.parametrize("bpm,first", [(120, 0.0), (120, 1.9), (90, 0.3), (174, 5.55), (60, 3.99), (128, None)])
def test_clock_puts_first_downbeat_on_a_bar(bpm, first):
    from karaoke import daw

    c = daw.Clock(bpm, first)
    bar = 4 * 60 / c.bpm
    if first is None:
        assert c.pad == 0
        return
    land = first + c.pad
    assert land >= bar - 1e-9  # por lo menos un compás de aire antes del primer 1
    assert abs(land / bar - round(land / bar)) < 1e-9
    assert c.pad < 2 * bar
    assert c.tick(first) % (4 * daw.PPQ) == 0


def test_clock_rejects_silly_tempo():
    from karaoke import daw

    assert daw.Clock(0, 1.0).bpm == 120 and daw.Clock(500, 1.0).bpm == 120


def test_local_filters_match_scipy():
    from karaoke import daw

    x = np.random.default_rng(1).random(500).astype(np.float32)
    assert daw._local_max(x, 7).shape == x.shape and daw._local_mean(x, 21).shape == x.shape
    nd = pytest.importorskip("scipy.ndimage")
    assert np.allclose(daw._local_max(x, 7), nd.maximum_filter1d(x, 7))
    assert np.allclose(daw._local_mean(x, 21), nd.uniform_filter1d(x, 21), atol=1e-5)


def test_drums_finds_the_kicks(tmp_path):
    import soundfile as sf

    from karaoke import daw, sonido

    sr, bpm, secs = sonido.SR, 120, 8.0
    y = np.random.default_rng(0).normal(0, 0.002, int(sr * secs)).astype(np.float32)
    t = np.arange(int(sr * 0.15)) / sr
    kick = (np.sin(2 * np.pi * 60 * t) * np.exp(-t * 30)).astype(np.float32) * 0.8
    n = 0
    for k in np.arange(0.25, secs - 0.2, 60 / bpm):
        i = int(k * sr)
        y[i:i + len(kick)] += kick[: len(y) - i]
        n += 1
    p = tmp_path / "drums.wav"
    sf.write(str(p), np.stack([y, y]).T, sr)
    tr = daw.drums(p, daw.Clock(bpm, 0.25))
    kicks = sum(1 for e in tr.ev if e[2][0] & 0xF0 == 0x90 and e[2][1] == daw.GM_KICK)
    assert abs(kicks - n) <= 2, (kicks, n)
