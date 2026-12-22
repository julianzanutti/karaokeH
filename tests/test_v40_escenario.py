"""4.0: el escenario de verdad (con el motor de verdad y sin placa de sonido) sobre un tema inventado."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
pytest.importorskip("karaoke.app.motor")
from PySide6.QtCore import QCoreApplication, QTimer  # noqa: E402

from karaoke.app import juego as J  # noqa: E402
from karaoke.app import nucleo as N  # noqa: E402
from karaoke.app.motor import Motor  # noqa: E402
from karaoke.config import Settings  # noqa: E402
from test_motor import SR, render, tone  # noqa: E402

LINES = [{"start": 4.0 * i + 2, "end": 4.0 * i + 5, "text": f"linea {i}", "words": []} for i in range(5)]


def make_song(folder: Path) -> None:
    (folder / "stems").mkdir(parents=True)
    x = tone(300, 24, SR, 0.2)
    for n in ("vocals", "drums", "bass", "other"):
        sf.write(str(folder / "stems" / f"{n}.flac"), np.stack([x, x], 1) * (n == "other"), SR, subtype="PCM_16")
    (folder / "lyrics.json").write_text(json.dumps({"lines": LINES}), "utf-8")
    (folder / "pitch.json").write_text(json.dumps({"hop": 0.02, "midi": [570] * 1200}), "utf-8")
    (folder / "acordes.json").write_text(json.dumps({
        "key": "Am", "bpm": 120, "beats": [0.5 * i for i in range(48)], "downbeat": 0, "meter": 4,
        "sheet": {"lines": [{"kind": "section", "text": n, "t": t} for t, n in ((0, "Verse"), (7.7, "Chorus"), (16.2, "Solo"))]},
        "chords": [{"t": 0, "e": 12, "n": "Am"}, {"t": 12, "e": 24, "n": "C"}]}), "utf-8")


@pytest.fixture()
def app(tmp_path, monkeypatch):
    qt = QCoreApplication.instance() or QCoreApplication([])
    monkeypatch.setattr(Motor, "output", lambda self, dev="": True)
    a = N.App(Settings(data_dir=tmp_path), 1)
    a.sent, a.toasts = [], []
    a.api = lambda method, path, body=None, ok=None, err=None: a.sent.append((method, path, body))
    a.api.get = lambda *k, **kw: None
    a.toasted.connect(a.toasts.append)
    make_song(a.s.song_dir(1))
    song = {"id": 1, "title": "Tema", "track": "Tema", "artist": "Alguien", "status": "ready", "done": 1, "options": {},
            "duration": 24.0, "rev": 1, "favorite": 0, "duet": 0, "created_at": 0, "play_count": 0}
    a.songs_by_id = {1: song}
    a.players = [{"id": 7, "name": "Ana", "avatar": "A", "color": "#fff"}, {"id": 8, "name": "Beto", "avatar": "B", "color": "#fff"}]
    a.qt = qt
    yield a
    # hay un solo motor: si la app de una prueba deja algo pendiente, le saca la carga a la siguiente. Los avisos en camino
    # (el detalle del tema) se atienden acá, sin tema puesto, y no cuando la siguiente ya está cargando
    a.stage.item = None
    qt.processEvents()
    a.loader.cancel()
    for t in a.findChildren(QTimer):
        t.stop()
    a.motor.close()


def spin(app, until, sec=15.0):
    end = time.time() + sec
    while not until():
        assert time.time() < end, f"no llegó: {app.stage.state} {app.loader.state} {app.loader.error} {app.motor.load_state()} {app.toasts}"
        app.qt.processEvents()
        time.sleep(0.01)


def begin(app, **setup):
    base = {"mode": "solo", "slots": [{"player_id": 7, "source": "none"}], "instrument": "guitarra", "key": 0, "tempo": 1.0}
    app.stage.start({"qid": 1, "song": app.songs_by_id[1], "setup": {**base, **setup}})
    spin(app, lambda: app.stage.state in ("playing", "count"))


def run(app, sec):
    """Deja correr el tema de a pedacitos, como la pantalla."""
    for _ in range(round(sec / 0.02)):
        render(app.motor, 0.02)
        app.stage.frame()
    app.qt.processEvents()


def test_count_then_tone_and_speed_without_stopping(app):
    st = app.stage
    begin(app)
    assert st.state == "playing" and app.motor.position < 0
    run(app, 0.1)
    assert st._counting == 4 and st._cview["segs"][0]["n"] == "Am"
    run(app, 2.1)
    assert st._counting == 0 and 0 < app.motor.position < 0.4
    st.control("key", 2)
    st.control("tempo", 0.8)
    assert st.state == "playing" and st._cview["segs"][0]["n"] == "Bm" and app.motor.tempo == pytest.approx(0.8)
    a = app.motor.position
    run(app, 1)
    assert app.motor.position - a == pytest.approx(0.8, abs=0.1)
    st.control("key_step", 9)
    assert st.setup["key"] == 6  # hasta media octava
    st.control("pause")
    assert st.state == "paused"


def test_part_repeats_on_the_beat_and_speeds_up(app):
    st = app.stage
    begin(app, start=4)
    run(app, 2.2)
    st.control("loop_section")
    a, b = st.practice.a, st.practice.b
    assert a % 2 == pytest.approx(0) and b % 2 == pytest.approx(0) and b > a  # al 1 del compás
    st.startTrainer(0.7, 0.8, 1)
    run(app, 0.04)
    assert st.speed == 0.7 and app.motor.rolling
    run(app, (b - a + 2) / 0.7 + 0.3)
    assert st.practice.passes == 1 and st.speed == 0.75
    run(app, (b - a + 2) / 0.75)
    assert st.speed == 0.8 and any("llegaste" in t for t in app.toasts)
    assert a - 2.2 < app.motor.position < b
    st.stopTrainer()
    st.control("section", 1)  # la repetición se muda a la parte que sigue
    assert st.practice.looping and st.practice.a > a
    assert not any("options" in (body or {}) for _, _, body in app.sent)  # la subida automática no pisa lo guardado


def test_last_part_repeats_and_never_ends_the_song(app):
    st = app.stage
    begin(app, start=20)
    run(app, 2.1)
    st.loopRange(20.1, 24)
    assert st.practice.b <= 24
    run(app, 13)
    assert st.state == "playing" and st.practice.passes >= 2
    st.control("loop_clear")
    run(app, 6)
    assert st.state == "off"


def test_map_seek_leaves_the_part(app):
    st = app.stage
    begin(app)
    run(app, 2.1)
    st.loopRange(2, 6)
    st.seekTo(3)
    assert st.practice.looping
    st.seekTo(15)
    assert not st.practice.looping and app.motor.position == pytest.approx(15, abs=0.1)


def test_moving_the_lyrics_does_not_move_the_notes():
    pitch = {"hop": 0.02, "midi": [600] * 500}
    P = J.Performance([{"start": 2, "end": 4, "text": "a"}], pitch, [{}], [[0]], offset=1.0)
    assert P.line_at(2.0) == -1 and P.line_at(3.5) == 0 and P.ref_at(2.0) == 60
    slow, fast = (J.Performance([{"start": 0, "end": 9, "text": "a"}], pitch, [{}], [[0]]) for _ in range(2))
    for P, tempo in ((slow, 0.5), (fast, 1.25)):  # la misma afinación da lo mismo a cualquier velocidad
        t = 0.0
        while t < 9.9:
            P.step([(60.0, t)], 0.02 * tempo)
            t += 0.02 * tempo
    assert abs(slow.score(0) - fast.score(0)) < 60


def test_range_and_comfortable_key():
    pitch = {"hop": 0.02, "midi": ([650] * 50 + [690] * 50 + [720] * 50) * 4}
    P = J.Performance([], pitch, [{}], [])
    assert P.sung_range(0) == {}
    P.p[0].sung.update({50: 200, 55: 300, 57: 200})
    assert P.sung_range(0) == {"lo": 50, "hi": 57}
    assert J.best_key(pitch, 48, 60) == 0  # cantado una octava abajo le queda perfecto
    assert J.best_key(pitch, 48, 57) == -3 and J.best_key(None, 48, 60) is None


def test_each_instrument_and_each_singer_keeps_its_own(app, monkeypatch):
    lb = app.lobby
    app.local["app_mode"] = "ensayo"
    app.local["instrument"] = "guitarra"
    lb.open(1)
    lb.setOption("key", 2)
    lb.setOption("capo", 3)
    lb.setOption("instrument", "piano")  # sin esperar: lo de recién es de la guitarra
    assert (lb.opts["key"], lb.opts["capo"]) == (0, 0)
    lb.setOption("tempo", 0.8)
    lb.setOption("instrument", "guitarra")
    assert (lb.opts["key"], lb.opts["capo"], lb.opts["tempo"]) == (2, 3, 1.0)
    saved = app.sent[-1][2]["options"]["ensayo"]
    assert saved["guitarra"]["key"] == 2 and saved["piano"]["tempo"] == 0.8
    lb.close()
    app.local["app_mode"] = "karaoke"
    app.mode = "solo"
    lb.open(1)
    lb.setPlayer(0, 7)
    lb.setOption("key", -2)
    lb._save_opts()
    assert "key" not in app.sent[-1][2]["options"]
    lb.setPlayer(0, 8)
    assert lb.opts["key"] == 0
    lb.setPlayer(0, 7)
    assert lb.opts["key"] == -2
    assert lb.setup_for({"mode": "solo", "song": app.songs_by_id[1], "players": [7]})["key"] == -2
    lb.close()


def test_take_keeps_voice_and_music_together(app, tmp_path):
    from karaoke.app import tomas
    rate = 48000
    x = np.zeros((rate * 3, 4), "<i2")
    x[rate, :2] = 9000  # el golpe de la música…
    x[rate + 4800, 2:] = 9000  # …y el de la voz, que llega 100 ms tarde
    (tmp_path / "t.pcm").write_bytes(x.tobytes())
    assert tomas.split(tmp_path / "t.pcm", tmp_path, rate, 0.1) == pytest.approx(3)
    m, v = (sf.read(str(tmp_path / f"{n}.wav"))[0] for n in ("instrumental", "vocals"))
    assert len(m) == len(v) == rate * 3 and abs(np.argmax(m[:, 0]) - np.argmax(v[:, 0])) <= 1
    out = [tomas.save(tmp_path, tmp_path / "g" / "Tema (Ana)", 1, 1, "wav", "Tema", "Ana") for _ in range(3)]
    assert [p.name for p in out] == ["Tema (Ana).wav", "Tema (Ana) (2).wav", "Tema (Ana) (3).wav"]


def test_records_and_plays_back_through_the_engine(app):
    v = app.motor.k.ke_phone_open()
    app.mics.voices["phone:m1"] = v
    app.mics.phones = {"m1": {"id": "m1", "name": "Ana", "player_id": 7}}
    app.mics.use = lambda keys: None
    begin(app, instrument="voz", slots=[{"player_id": 7, "source": "phone:m1"}])
    spin(app, lambda: app.stage.state == "playing")
    assert app.take.rec
    for _ in range(24):  # el que escribe al disco va en otro hilo: acá se pide el sonido mucho más rápido que en vivo
        run(app, 0.5)
        time.sleep(0.03)
    app.stage.quit()
    spin(app, lambda: app.take.info and not app.take.busy)
    assert app.take.info["who"] == "Ana" and app.take.info["seconds"] == pytest.approx(12, abs=0.5)
    app.take.play()
    spin(app, lambda: app.take.playing or app.toasts)
    assert app.take.playing, app.toasts
    x = render(app.motor, 1)
    assert np.abs(x).max() > 0.1
    app.take.stop_play()
    assert app.loader.key is None and not app.motor.playing
