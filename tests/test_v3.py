"""Pruebas de la 3.0: errores que se arreglaron en la revisión, permisos de los celulares y noche que sobrevive."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def make(tmp_path, **kw):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.server import create_app

    app = create_app(Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "models"), start_worker=False)
    c = TestClient(app, **kw)
    c.app_ = app
    return c


def add(c):
    return c.post("/api/songs", json={"input": "https://youtu.be/T_FkEw27XJ0"}).json()["song"]["id"]


def test_title_with_guest_before_the_dash():
    from karaoke.youtube import split_title

    assert split_title("WOS ft Indio Solari - QUEMARÉS", "WOS DS3") == ("WOS", "QUEMARÉS")
    assert split_title("Artista - Tema ft. Otro", "X") == ("Artista", "Tema")
    assert split_title("Craft - Gift") == ("Craft", "Gift")


def test_failed_extra_job_keeps_song_singable(tmp_path, monkeypatch):
    with make(tmp_path) as c:
        sid = add(c)
        pl, db = c.app_.state.pipeline, c.app_.state.db
        d = c.app_.state.settings.song_dir(sid)
        (d / "stems").mkdir(parents=True)
        for s in ("vocals", "drums", "bass", "other"):
            (d / "stems" / f"{s}.flac").write_bytes(b"x")
        (d / "lyrics.json").write_text('{"lines": []}')
        (d / "pitch.json").write_text("{}")
        db.update_song(sid, status="ready")

        def boom(*a, **k):
            raise RuntimeError("no anduvo")

        from karaoke import separate

        monkeypatch.setattr(separate, "separate_backing", boom)
        db.update_song(sid, done=1)
        notes = []
        pl.notify = notes.append
        import time

        import karaoke.pipeline as P

        monkeypatch.setattr(P, "WAIT", [0.01, 0.01, 0.01])  # se reintenta 3 veces antes de avisar
        pl.start()
        pl.enqueue(sid, "backing")
        for _ in range(100):
            pl.q.join()
            if any(n.get("type") == "notice" for n in notes):
                break
            time.sleep(0.05)
        assert db.get_song(sid)["status"] == "ready"
        assert any(n.get("type") == "notice" for n in notes)


def test_phones_cannot_delete_or_change_settings(tmp_path):
    with make(tmp_path, client=("192.168.0.50", 5000)) as c:
        sid = add(c)  # agregar sí
        p = c.post("/api/players", json={"name": "Ana"}).json()
        assert c.post(f"/api/songs/{sid}/favorite", json={"player_id": p["id"], "on": True}).status_code == 200
        assert c.get("/api/songs").status_code == 200
        for r in (c.delete(f"/api/songs/{sid}"), c.post("/api/settings", json={"reverb": 1}),
                  c.post("/api/import", json={"paths": ["C:/x.mp3"]}), c.delete(f"/api/players/{p['id']}"),
                  c.post(f"/api/songs/{sid}/retry"), c.patch(f"/api/songs/{sid}", json={"title": "x"})):
            assert r.status_code == 403
        with c.websocket_connect("/ws") as ws:  # tampoco puede hacerse pasar por la pantalla
            ws.receive_json()
            ws.send_json({"type": "hello", "role": "tv"})
            ws.send_json({"type": "play_now", "song_id": sid})
            ws.send_json({"type": "enqueue", "song_id": sid})
            st = ws.receive_json()
            assert st["now"] is None and len(st["queue"]) == 1


def test_other_websites_are_rejected(tmp_path):
    from starlette.websockets import WebSocketDisconnect

    with make(tmp_path) as c:
        assert c.post("/api/settings", json={}, headers={"origin": "https://evil.example"}).status_code == 403
        assert c.post("/api/settings", json={}, headers={"origin": "http://testserver"}).status_code == 200
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
                ws.receive_json()


def test_bad_message_does_not_drop_the_phone(tmp_path):
    with make(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_text("esto no es json")
        ws.send_json({"type": "enqueue", "song_id": 999})
        ws.send_json({"type": "enqueue"})
        ws.send_json(["raro"])
        sid = add(c)
        ws.receive_json()  # aviso del tema nuevo
        ws.send_json({"type": "enqueue", "song_id": sid})
        msg = ws.receive_json()
        while "queue" not in msg:  # avisos de la cola de preparación (desde la 3.4) y del tema
            msg = ws.receive_json()
        assert len(msg["queue"]) == 1


def test_night_survives_a_restart(tmp_path):
    with make(tmp_path) as c:
        sid = add(c)
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
            ws.send_json({"type": "enqueue", "song_id": sid, "mode": "solo"})
            ws.receive_json()
        started = c.app_.state.room.started
    with make(tmp_path) as c:
        assert [q["song_id"] for q in c.app_.state.room.queue] == [sid]
        assert c.app_.state.room.started == pytest.approx(started)
    from karaoke.pipeline import read_json, write_json

    f = tmp_path / "lib" / "room.json"
    data = read_json(f)
    write_json(f, {**data, "saved": time.time() - 20 * 3600})
    with make(tmp_path) as c:
        assert c.app_.state.room.queue == []  # otra noche: cola nueva


def test_changing_whisper_model_takes_effect(monkeypatch):
    import types

    from karaoke import align, config

    made = []
    fake = types.ModuleType("faster_whisper")
    fake.WhisperModel = lambda name, **k: made.append(name) or object()
    monkeypatch.setitem(sys.modules, "faster_whisper", fake)
    monkeypatch.setattr(config, "prepare_cuda_dlls", lambda: None)
    align.unload_whisper()
    for name in ("a", "a", "b"):
        align.load_whisper(name, "cpu")
    align.unload_whisper()
    assert made == ["a", "b"]


def test_can_start_needs_a_safe_lead():
    from karaoke.pipeline import can_start

    assert can_start(30, 210, 5.0)
    assert not can_start(20, 210, 5.0)  # muy poco
    assert not can_start(60, 210, 0.5)  # PC lenta: la separación se quedaría atrás
    assert can_start(20, 20, 0.1)  # ya está todo


def test_partial_lyrics_mix_heard_and_internet_times():
    from karaoke.align import lines_partial

    lines = [{"start": 10.0 * i, "text": "hola que tal"} for i in range(1, 7)]

    def ws(t, conf=-0.2):
        return [{"w": w, "start": t + k, "end": t + k + 0.8, "conf": conf} for k, w in enumerate(("hola", "que", "tal"))]

    words = [ws(12.0), ws(22.0)] + [[{"w": w} for w in ("hola", "que", "tal")]] * 4
    out = lines_partial(lines, words, True, 28.0, 80.0)
    assert [round(x["start"]) for x in out] == [12, 22, 32, 42, 52, 62]  # las que faltan, corridas 2 s
    assert all(x["words"] and x["end"] > x["start"] for x in out)
    bad = [ws(12.0, -4), ws(16.0, -4), ws(22.0, -4)] + words[3:]
    assert lines_partial(lines, bad, True, 28.0, 80.0) is None  # no es esta letra
    assert lines_partial([{"start": None, "text": "hola que tal"}] * 6, words, False, 28.0, 80.0) is None
