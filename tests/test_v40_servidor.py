"""Pruebas de la 4.0, lado del servidor: un celular colgado no frena a nadie, turnos que no se repiten, búsquedas de 11
letras, listas de temas, práctica, registro de cada cantante, letra a medio afinar, errores en palabras y mezclas."""
from __future__ import annotations

import asyncio
import datetime
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from karaoke import server as S  # noqa: E402
from karaoke.db import DB  # noqa: E402

PHONE = ("192.168.0.9", 5000)


def make(tmp_path, **kw):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings

    app = S.create_app(Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "models"), start_worker=False)
    c = TestClient(app, **kw)
    c.app_ = app
    return c


def songs(c, n: int) -> list[int]:
    db = c.app_.state.db
    ids = [db.add_song(f"u{i}", f"id{i}", f"Tema {i}")[0] for i in range(n)]
    for sid in ids:
        db.update_song(sid, status="ready")
    return ids


def until(ws, kind: str) -> dict:
    for _ in range(40):
        if (m := ws.receive_json())["type"] == kind:
            return m
    raise AssertionError(f"no llegó {kind}")


# ---------------------------------------------------------------- la sala: cada cliente con su cola de salida
class FakeWs:
    def __init__(self, stuck: bool = False):
        self.got, self.stuck = [], stuck

    async def send_text(self, data):
        if self.stuck:
            await asyncio.Event().wait()
        self.got.append(data)

    send_bytes = send_text


def test_outbox_keeps_order_and_only_the_last_room():
    async def go():
        ws = FakeWs()
        out = S.Outbox(ws, 1)
        for data, tag in [("sala 1", "room"), ("aviso", None), ("tema 3", ("song", 3)), ("sala 2", "room"),
                          ("tema 4", ("song", 4)), ("sala 3", "room"), ("aviso", None)]:
            out.put(data, tag)
        for i in range(S.MAX_VOICE + 10):
            out.put(bytes([i]))
        t = asyncio.create_task(out.run())
        await asyncio.sleep(0.02)
        out.put("sala 4", "room")
        await asyncio.sleep(0.02)
        t.cancel()
        return ws.got

    got = asyncio.run(go())
    assert [x for x in got if isinstance(x, str)] == ["aviso", "tema 3", "tema 4", "sala 3", "aviso", "sala 4"]
    voice = [x for x in got if isinstance(x, bytes)]
    assert len(voice) == S.MAX_VOICE and voice[-1] == bytes([S.MAX_VOICE + 9])  # de la voz se tira lo más viejo


def test_outbox_gives_up_on_who_does_not_receive(monkeypatch):
    monkeypatch.setattr(S, "MAX_PENDING", 5)

    async def go():
        with pytest.raises(asyncio.TimeoutError):
            out = S.Outbox(FakeWs(stuck=True), 0.05)
            out.put("hola")
            await out.run()
        out = S.Outbox(FakeWs(), 1)
        for i in range(6):
            out.put(str(i))
        await asyncio.wait_for(out.run(), 1)  # demasiado atrasado: termina sola

    asyncio.run(go())


def test_stuck_phone_does_not_stop_the_tv(tmp_path, monkeypatch):
    """Con uvicorn de verdad: un celular con micrófono que deja de leer. La tele sigue con respuesta inmediata y el
    micrófono fantasma se va."""
    import base64
    import os
    import socket

    import uvicorn
    from websockets.sync.client import connect

    from karaoke.config import Settings

    monkeypatch.setattr(S, "PATIENCE_TV", 0.5)  # acá los dos salen de esta PC
    app = S.create_app(Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m"), start_worker=False)
    db, room = app.state.db, app.state.room
    for i in range(12):
        room.add(db.add_song(f"u{i}", f"id{i}", "Tema " * 400)[0])
    ana = db.get_or_create_player("Ana")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    while not srv.started:
        time.sleep(0.02)
    phone = socket.socket()
    try:
        with connect(f"ws://127.0.0.1:{port}/ws", max_size=None) as tv:
            tv.send(json.dumps({"type": "hello", "role": "tv"}))

            def ask() -> dict:
                """Un pedido de la tele y su respuesta."""
                tv.send(json.dumps({"type": "move", "qid": room.queue[0]["qid"], "delta": 1}))
                while (m := json.loads(tv.recv(timeout=5)))["type"] != "room":
                    pass
                return m

            phone.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
            phone.connect(("127.0.0.1", port))
            phone.sendall((f"GET /ws HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: "
                           f"{base64.b64encode(os.urandom(16)).decode()}\r\n\r\n").encode())
            phone.recv(100)
            hello = json.dumps({"type": "hello", "role": "mic", "player_id": ana["id"]}).encode()
            phone.sendall(bytes([0x81, 0x80 | len(hello)]) + b"\0\0\0\0" + hello)  # y de acá en más no lee nada
            while not ask()["mics"]:
                time.sleep(0.02)
            worst, end, seen = 0.0, time.monotonic() + 15, True
            while seen and time.monotonic() < end:
                a = time.monotonic()
                seen = bool(ask()["mics"])
                worst = max(worst, time.monotonic() - a)
                time.sleep(0.005)
            assert not seen and worst < 0.45
    finally:
        phone.close()
        srv.should_exit = True
        th.join(10)


def test_knob_sends_only_the_mix_and_the_room_once(tmp_path):
    with make(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.receive_json()
        for v in (0.1, 0.2, 0.3):
            ws.send_json({"type": "options", "options": {"guide": v}})
        got = [ws.receive_json()]
        while got[-1]["type"] != "room":
            got.append(ws.receive_json())
        assert {m["type"] for m in got[:-1]} == {"options"} and got[-2]["options"]["guide"] == 0.3
        assert got[-1]["options"]["guide"] == 0.3


def test_boot_and_turn_ids_do_not_repeat(tmp_path, monkeypatch):
    with make(tmp_path) as c:
        sid = songs(c, 1)[0]
        with c.websocket_connect("/ws") as ws:
            boot = ws.receive_json()["boot"]
            ws.send_json({"type": "enqueue", "song_id": sid})
            first = until(ws, "room")["queue"][0]["qid"]
        for _ in range(500):  # muchos turnos en un rato: los ids se adelantan al reloj
            c.app_.state.room.add(sid)
        c.app_.state.room.save()
        last = c.app_.state.room.last_id
    assert first > 1_700_000_000 and last < 2**31  # entra en un entero de QML
    with make(tmp_path) as c, c.websocket_connect("/ws") as ws:
        m = ws.receive_json()
        assert m["boot"] != boot and min(q["qid"] for q in m["queue"]) > last


# ---------------------------------------------------------------- buscar y agregar
@pytest.mark.parametrize("text", ["Babasonicos", "Evanescence", "RADIOACTIVE", "inolvidable", "LosPalmeras", "Eminem-Stan",
                                  "McCartney-1", "Coldplay123", "Callejeros1"])
def test_eleven_letters_are_a_search(text):
    from karaoke.youtube import youtube_id

    assert len(text) == 11 and youtube_id(text) is None
    assert youtube_id(f"https://youtu.be/{text}") == text  # en un link sí es el código


@pytest.mark.parametrize("vid", ["T_FkEw27XJ0", "dQw4w9WgXcQ", "0W2NVt5ZR-I", "UxfTDxxzjBE", "kqcZ4psCJCE", "O_gZxjZMOOw"])
def test_real_ids_are_ids(vid):
    from karaoke.youtube import youtube_id

    assert youtube_id(vid) == vid


def test_batch_and_import_say_what_was_left_out(tmp_path, monkeypatch):
    from karaoke import youtube

    monkeypatch.setattr(youtube, "MAX_LIST", 3)
    links = [f"https://youtu.be/T_FkEw27X0{i}" for i in range(5)]
    with make(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.receive_json()
        assert c.post("/api/songs/batch", json={"items": links}).json() == {"accepted": 3, "left_out": 2}
        text = until(ws, "notice")["text"]
        assert "3 de 3" in text and "Faltan 2" in text
        files = []
        for i in range(4):
            files.append(tmp_path / f"{i}.mp3")
            files[-1].write_bytes(b"x")
        r = c.post("/api/import", json={"paths": [str(f) for f in files]}).json()
        assert len(r["added"]) == 3 and "Faltan 1" in r["errors"][0]


def test_long_playlist_is_not_cut_in_silence(tmp_path, monkeypatch):
    import types

    from karaoke import youtube

    class Ydl:
        def __init__(self, opts):
            self.n = opts["playlistend"]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

        def extract_info(self, url, download):
            total = 450 if "larga" in url else 2
            return {"title": "Rock", "playlist_count": 450 if "larga" in url else 5,
                    "entries": [{"id": f"T_FkEw2{i:04d}", "title": "x"} for i in range(min(self.n, total))]}

    monkeypatch.setitem(sys.modules, "yt_dlp", types.SimpleNamespace(YoutubeDL=Ydl))
    monkeypatch.setattr(youtube, "ffmpeg_exe", lambda: "ffmpeg")
    short = youtube.playlist("https://www.youtube.com/playlist?list=corta")
    assert (short["total"], short["cut"]) == (2, False)  # tres borrados: no "faltan"
    with make(tmp_path) as c, c.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "hello", "role": "tv"})
        r = c.post("/api/songs", json={"input": "https://www.youtube.com/playlist?list=larga"}).json()["playlist"]
        assert len(r["items"]) == 300 and r["total"] == 450 and r["cut"]
        text = until(ws, "notice")["text"]
        assert "450" in text and "300" in text


def test_retry_all(tmp_path):
    with make(tmp_path) as c:
        a, b, x = songs(c, 3)
        db = c.app_.state.db
        for sid in (a, x):
            db.update_song(sid, status="error", error="Sin conexión a internet.")
        assert c.post("/api/proc", json={"action": "retry_all"}).json()["order"] == [a, x]
        assert [db.get_song(i)["status"] for i in (a, b, x)] == ["queued", "ready", "queued"] and not db.get_song(a)["error"]


def test_waiting_requests_can_be_dropped_and_the_offset_waits_for_the_new_lyrics(tmp_path):
    with make(tmp_path) as c:
        a, b = songs(c, 2)
        db = c.app_.state.db
        for sid in (a, b):
            (stems := c.app_.state.settings.song_dir(sid) / "stems").mkdir(parents=True)
            (stems / "vocals.flac").write_bytes(b"x")
            db.update_song(sid, lyrics_offset=0.4)
            assert c.post(f"/api/songs/{sid}/lyrics", json={}).status_code == 200
        assert db.get_song(a)["lyrics_offset"] == 0.4  # si no se consigue otra letra, el corrimiento sigue valiendo
        ask = lambda **k: [j["song_id"] for j in c.post("/api/proc", json={"action": "drop_jobs", **k}).json()["jobs"]]  # noqa: E731
        assert ask(song_id=a) == [b] and ask() == []


# ---------------------------------------------------------------- errores en palabras
def test_no_bare_500(tmp_path, monkeypatch):
    from karaoke import youtube

    def fail(e):
        def f(*a, **k):
            raise e

        return f

    with make(tmp_path) as c:
        monkeypatch.setattr(youtube, "search", fail(OSError("<urlopen error [Errno 11001] getaddrinfo failed>")))
        for r in (c.post("/api/songs", json={"input": "soda stereo"}), c.get("/api/search?q=soda")):
            assert r.status_code == 503 and "internet" in r.json()["detail"]
        sid = songs(c, 1)[0]
        monkeypatch.setattr(c.app_.state.pipeline, "export_mix", fail(PermissionError(13, "en uso")))
        r = c.post(f"/api/songs/{sid}/mix", json={})
        assert r.status_code == 409 and "abierto en otro programa" in r.json()["detail"]
        monkeypatch.setattr(c.app_.state.pipeline, "export_daw", fail(OSError(28, "No space left on device")))
        r = c.post(f"/api/songs/{sid}/daw", json={})
        assert r.status_code == 507 and "disco" in r.json()["detail"]
        r = c.post("/api/scores", json={"nada": 1})
        assert r.status_code == 500 and r.json()["detail"].startswith("Algo falló")


def test_phones_do_not_get_paths(tmp_path):
    with make(tmp_path) as c:
        assert c.get("/api/info").json()["data_dir"]
        sid = songs(c, 1)[0]
        d = c.app_.state.settings.song_dir(sid)
        d.mkdir(parents=True)
        for n in ("meta.json", "lyrics.json"):
            (d / n).write_text("{}", encoding="utf-8")
        assert c.get(f"/media/{sid}/meta.json").status_code == 200
    with make(tmp_path, client=PHONE) as c:
        info = c.get("/api/info")
        assert "data_dir" not in info.json() and str(tmp_path.name) not in info.text and info.json()["version"]
        assert c.get(f"/media/{sid}/meta.json").status_code == 404 and c.get(f"/media/{sid}/lyrics.json").status_code == 200


# ---------------------------------------------------------------- letra
def test_lyrics_edits_do_not_step_on_the_final_ones(tmp_path):
    line = {"text": "hola que tal", "start": 1.0, "end": 2.0, "words": []}
    with make(tmp_path) as c:
        sid = songs(c, 1)[0]
        f = c.app_.state.settings.song_dir(sid) / "lyrics.json"
        f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"lines": [line], "partial": True}), encoding="utf-8")
        url = f"/api/songs/{sid}/lyrics"
        r = c.put(url, json={"lines": [line]})
        assert r.status_code == 409 and "afinando" in r.json()["detail"]
        f.write_text(json.dumps({"lines": [{**line, "start": 1.31, "end": 2.2}]}), encoding="utf-8")  # llegó la definitiva
        r = c.put(url, json={"lines": [{**line, "text": "hola"}], "was": [line]})
        assert r.status_code == 409 and "cambió" in r.json()["detail"]
        was = json.loads(f.read_text(encoding="utf-8"))["lines"]
        was[0]["part"] = "a"  # las partes que pone la pantalla no cuentan
        assert c.put(url, json={"lines": [{**was[0], "text": "hola"}], "was": was}).json()["lines"][0]["text"] == "hola"
        assert c.put(url, json={"lines": [line]}).status_code == 200  # sin "was" (pantalla vieja) anda como siempre


class FakeLrclib:
    def __init__(self, *answers):
        self.answers, self.asked = list(answers), 0

    def get(self, url, params):
        import httpx

        self.asked += 1
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        code, body = a
        return httpx.Response(code, text=body if isinstance(body, str) else json.dumps(body))


def test_lyrics_down_is_not_no_lyrics(monkeypatch):
    import httpx

    from karaoke import lyrics as L

    waits = []
    monkeypatch.setattr(L.time, "sleep", waits.append)
    good = {"trackName": "Tema", "artistName": "Artista", "duration": 200, "syncedLyrics": "[00:01.00]a"}

    def ask(*answers):
        c = FakeLrclib(*answers)
        return L.search_lrclib("Artista", "Tema", 200, client=c), c.asked

    assert ask((200, []))[0] is None and not waits  # contestó que no la tiene
    for bad in ((503, ""), (429, ""), httpx.ConnectError("x"), (200, "<html>Entrá al wifi del hotel</html>")):
        with pytest.raises(L.LyricsDown):
            ask(bad)
    assert len(waits) == 4  # un solo reintento cada vez
    assert ask((503, ""), (503, ""), (503, ""), (200, [good])) == (good, 4)
    assert ask((200, [good])) == (good, 1)
    with pytest.raises(L.LyricsDown):  # algo contestó que no y lo demás no contestó: no se sabe
        ask((200, []), (503, ""))


# ---------------------------------------------------------------- listas
def test_lists_api(tmp_path):
    with make(tmp_path) as c:
        a, b, x = songs(c, 3)
        with c.websocket_connect("/ws") as ws:
            ws.receive_json()
            assert c.get("/api/lists").json() == []
            one = c.post("/api/lists", json={"name": "  Ensayo   del jueves "}).json()
            assert one["name"] == "Ensayo del jueves" and one["songs"] == [] and one["updated_at"] > 0
            assert until(ws, "lists")["lists"] == [one]
            two = c.post("/api/lists", json={"name": "x" * 90, "songs": [{"song_id": a}]}).json()
            assert len(two["name"]) == 60 and two["songs"] == [{"song_id": a, "key": None, "tempo": None, "note": ""}]
            url = f"/api/lists/{one['id']}"
            r = c.patch(url, json={"songs": [
                {"song_id": b, "key": 9, "tempo": 0.875, "note": " entra el bajo " + "z" * 300}, {"song_id": a, "key": -2},
                {"song_id": b, "tempo": 3}, {"song_id": 999}]}).json()
            assert [(s["song_id"], s["key"], s["tempo"]) for s in r["songs"]] == [(b, 6, 0.88), (a, -2, None), (b, None, 1.3)]
            assert r["songs"][0]["note"].startswith("entra") and len(r["songs"][0]["note"]) == 200
            assert [q["id"] for q in c.get("/api/lists").json()] == [one["id"], two["id"]]  # la que se tocó último, primera
            assert c.patch(url, json={"name": "Show"}).json()["songs"] == r["songs"]  # solo el nombre
            for bad in ({"name": "  "}, {"songs": [{"song_id": a}] * 201}, {"songs": "x"}, {"songs": [{"key": 1}]}, {"songs": [3]}):
                e = c.patch(url, json=bad)
                assert e.status_code == 400 and isinstance(e.json()["detail"], str)
            assert c.post("/api/lists", json={}).status_code == 400
            assert c.patch("/api/lists/99", json={"name": "z"}).status_code == 404
            assert c.get("/api/lists").json()[0]["name"] == "Show"  # los pedidos rechazados no cambiaron nada
            # a la cola, desde el segundo
            assert c.post(f"{url}/queue", json={"from": 1}).json() == {"queued": 2}
            m = until(ws, "room")
            assert [(q["song"]["id"], q["mode"], q["players"]) for q in m["queue"]] == [(a, "solo", []), (b, "solo", [])]
            assert m["queue"][0]["from_list"] == {"id": one["id"], "pos": 1, "key": -2, "tempo": None, "note": ""}
            assert c.post(f"{url}/queue").json() == {"queued": 3}
            # borrar un tema lo saca de las listas y avisa; la otra lista se borra entera
            c.delete(f"/api/songs/{b}")
            until(ws, "deleted")
            assert [s["song_id"] for s in until(ws, "lists")["lists"][0]["songs"]] == [a]
            assert c.delete(f"/api/lists/{two['id']}").json() == {"ok": True} and len(until(ws, "lists")["lists"]) == 1
    with make(tmp_path) as c:  # el tono de la lista sobrevive a que se cierre la app
        assert [q["from_list"]["key"] for q in c.app_.state.room.queue] == [-2, -2]


def test_phones_only_look_at_lists(tmp_path):
    with make(tmp_path) as c:
        sid = songs(c, 1)[0]
        lid = c.post("/api/lists", json={"name": "Show", "songs": [{"song_id": sid}]}).json()["id"]
    with make(tmp_path, client=PHONE) as c:
        assert c.get("/api/lists").json()[0]["name"] == "Show" and c.get("/api/practice").status_code == 200
        for r in (c.post("/api/lists", json={"name": "x"}), c.patch(f"/api/lists/{lid}", json={"name": "x"}),
                  c.delete(f"/api/lists/{lid}"), c.post(f"/api/lists/{lid}/queue"),
                  c.post(f"/api/songs/{sid}/practice", json={"seconds": 5})):
            assert r.status_code == 403


# ---------------------------------------------------------------- práctica
def test_practice_log(tmp_path):
    today = datetime.date.today().isoformat()
    old = (datetime.date.today() - datetime.timedelta(days=40)).isoformat()
    with make(tmp_path) as c:
        a, b = songs(c, 2)
        db = c.app_.state.db
        assert (db.get_song(a)["practice_s"], db.get_song(a)["practice_last"]) == (0, "")
        for secs, tempo in ((60, 0.7), (30, 0.9), (30, 0.8)):
            r = c.post(f"/api/songs/{a}/practice", json={"seconds": secs, "instrument": "guitarra", "tempo": tempo}).json()
        assert r["id"] == a and r["practice_s"] == 120 and r["practice_last"] == today
        c.post(f"/api/songs/{a}/practice", json={"seconds": 1e9, "instrument": "bajo"})
        c.post(f"/api/songs/{b}/practice", json={"seconds": -5, "instrument": "bajo"})  # nada que anotar
        c.post(f"/api/songs/{b}/practice", content='{"seconds": NaN}', headers={"content-type": "application/json"})
        assert c.post("/api/songs/99/practice", json={"seconds": 5}).status_code == 404
        db.add_practice(b, 100, "voz", 1.0, old)
        p = c.get("/api/practice").json()
        assert p["days"] == [{"day": today, "seconds": 14520}] and p["total"] == 14520
        assert p["songs"] == [{"song_id": a, "seconds": 14520, "last": today, "tempo": 1.0}]
        p = c.get("/api/practice?days=60").json()
        assert [d["day"] for d in p["days"]] == [old, today] and [s["song_id"] for s in p["songs"]] == [a, b]
        rows = {s["id"]: s for s in c.get("/api/songs").json()}
        assert (rows[b]["practice_s"], rows[b]["practice_last"]) == (100, old) and rows[a]["practice_s"] == 14520
        c.delete(f"/api/songs/{a}")
        assert [s["song_id"] for s in c.get("/api/practice?days=60").json()["songs"]] == [b]


# ---------------------------------------------------------------- ajustes de cada tema, cantantes, preferencias
def test_song_options_of_the_4():
    f = S.clean_song_options
    assert f({"cents": -80, "tempo": 0.873, "state": "casi"}) == {"cents": -50, "tempo": 0.87, "state": "casi"}
    assert f({"state": "", "cents": 12.6}) == {"state": "", "cents": 13} and f({"state": "otra"}) == {}
    assert f({"ensayo": {"bajo": {"cents": 7, "tempo": 0.66}}}) == {"ensayo": {"bajo": {"cents": 7, "tempo": 0.66}}}
    assert f({"tempo": float("nan"), "key": float("nan")}) == {"tempo": 1.0, "key": 0}


def test_player_range_moves_slowly(tmp_path):
    with make(tmp_path) as c:
        sid = songs(c, 1)[0]
        p = c.post("/api/players", json={"name": "Ana"}).json()
        assert (p["lo"], p["hi"]) == (0, 0)

        def sing(**details):
            c.post("/api/scores", json={"song_id": sid, "results": [{"player_id": p["id"], "score": 5, "details": details}]})
            return {k: c.get("/api/players").json()[0][k] for k in ("lo", "hi")}

        for bad in ({}, {"lo": 60, "hi": 50}, {"lo": 5, "hi": 70}, {"lo": 50}, {"lo": "50", "hi": 70}, {"lo": 50, "hi": 170}):
            assert sing(**bad) == {"lo": 0, "hi": 0}
        assert sing(lo=50, hi=70) == {"lo": 50, "hi": 70}
        assert sing(lo=40, hi=80) == {"lo": 47, "hi": 73}
        c.post("/api/scores", json={"song_id": sid, "score": 5, "results": [{"score": 1, "details": {"lo": 1, "hi": 2}}]})
        assert c.patch(f"/api/players/{p['id']}", json={"lo": 1}).json()["lo"] == 47  # a mano no se toca


def test_old_database_gets_the_new_columns(tmp_path):
    import sqlite3

    con = sqlite3.connect(tmp_path / "k.db")
    con.execute("CREATE TABLE players (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE, color TEXT, created_at REAL)")
    con.execute("INSERT INTO players (name, created_at) VALUES ('Ana', 0)")
    con.commit()
    con.close()
    db = DB(tmp_path / "k.db")
    assert db.list_players()[0]["lo"] == 0 and db.lists() == []
    assert db._q("PRAGMA synchronous")[0]["synchronous"] == 1  # NORMAL: cada avance no espera al disco


def prefs(tmp_path):
    from karaoke.config import Settings
    from karaoke.prefs import Prefs

    return Prefs(Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m"))


def test_new_prefs(tmp_path):
    p = prefs(tmp_path)
    assert (p["record"], p["tuner_a4"], p["next_notice"], p["sheet_size"], p["note_lane"]) == (True, 440, True, 1.0, True)
    p.update({"tuner_a4": 500, "sheet_size": 9})
    assert p["tuner_a4"] == 446 and type(p["tuner_a4"]) is int and p["sheet_size"] == 1.6
    p.update({"tuner_a4": 441.6})
    assert p["tuner_a4"] == 442 and type(prefs(tmp_path)["tuner_a4"]) is int
    for bad in ({"tuner_a4": "la"}, {"tuner_a4": float("nan")}, {"record": 1}):
        with pytest.raises(ValueError):
            p.update(bad)


def test_reset_keeps_what_suits_this_machine(tmp_path, monkeypatch):
    from karaoke import prefs as P

    monkeypatch.setattr(P.sys, "platform", "win32")
    monkeypatch.setattr(P, "ROOT", tmp_path)
    p = prefs(tmp_path)
    assert p.reset()["separation"] == "alta"  # sin nota del instalador: los de fábrica
    (tmp_path / "runtime").mkdir()
    (tmp_path / "runtime" / "pc.json").write_text(json.dumps({"variant": "cpu", "gpu": "", "vram": 0.0}), encoding="utf-8")
    p.update({"separation": "alta", "ui_volume": 0.1})
    v = p.reset()
    assert (v["separation"], v["whisper_model"], v["lite_mode"], v["ui_volume"]) == ("rapida", "large-v3-turbo", True, 0.5)
    assert P.pc_defaults({"variant": "cu128", "vram": 12.0}) == {} and "lite_mode" not in P.pc_defaults({"variant": "cu128", "vram": 4.0})


# ---------------------------------------------------------------- mezclas y archivos propios
def tone(path: Path, hz: float, secs: float = 1.0) -> None:
    from karaoke.config import ffmpeg_exe

    subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={hz}:duration={secs}", "-ar", "44100",
                    "-ac", "2", str(path)], check=True)


def pitch_of(path: Path) -> float:
    import numpy as np
    import soundfile as sf

    x, sr = sf.read(path)
    x = x[:, 0][: sr] * np.hanning(min(sr, len(x)))
    spec = np.abs(np.fft.rfft(x, sr * 8))
    return float(np.argmax(spec)) / 8


def test_mix_with_cents_uses_only_what_sounds(tmp_path):
    from karaoke import mezcla
    from karaoke.variants import make_variant

    stems = tmp_path / "stems"
    stems.mkdir()
    for n, hz in {"vocals": 300, "lead": 300, "backing": 500, "drums": 700, "bass": 110, "other": 440}.items():
        tone(stems / f"{n}.flac", hz)
    have = [p.stem for p in stems.glob("*.flac")]
    mix = {"guide": 0, "backing": 1, "drums": 0, "bass": 0, "other": 1}
    only = mezcla.audible(have, mix)
    assert only == {"backing": 1.0, "other": 1.0}
    rel = make_variant(stems, 0, 1, cents=50, only=only)
    d = tmp_path / rel
    assert rel != "stems" and {p.stem for p in d.glob("*.flac")} == set(only)
    assert pitch_of(d / "other.flac") == pytest.approx(440 * 2 ** (0.5 / 12), abs=1.5)
    out = mezcla.export(d, tmp_path / "o", "A", "T", mix, 0, 1.0, "wav", 50)  # con las que quedaron: coros y guitarras
    assert "afinación +50" in out.name and "sin voz" in out.name and out.stat().st_size > 100_000
    assert mezcla.which(["bass", "other", "vocals"]) == ["vocals", "bass", "other"]
    assert mezcla.which(["vocals", "instrumental"]) == ["vocals", "instrumental"]
    with pytest.raises(RuntimeError, match="silencio"):
        mezcla.audible(have, dict.fromkeys(mix, 0))


def test_failed_variant_leaves_nothing(tmp_path):
    from karaoke.variants import make_variant

    stems = tmp_path / "stems"
    stems.mkdir()
    (stems / "other.flac").write_bytes(b"esto no es un flac")
    with pytest.raises(RuntimeError):
        make_variant(stems, 2, 1)
    assert [p.name for p in stems.iterdir()] == ["other.flac"]


def test_mix_endpoint_passes_the_fine_tuning(tmp_path, monkeypatch):
    with make(tmp_path) as c:
        sid = songs(c, 1)[0]
        seen = []
        monkeypatch.setattr(c.app_.state.pipeline, "export_mix", lambda *a, **k: seen.append((*a, k)) or tmp_path / "x.mp3")
        assert c.post(f"/api/songs/{sid}/mix", json={"mix": {"drums": 0}, "key": 2, "tempo": 0.87, "cents": -12.4}).status_code == 200
        assert seen[0][2:4] == (2, 0.87) and seen[0][5] == {"cents": -12} and seen[0][1]["drums"] == 0
        assert c.post(f"/api/songs/{sid}/variant", json={"key": 1}).status_code in (404, 405)


def test_own_video_can_wait(tmp_path):
    """El sonido, la portada y los datos primero; el video después, sin frenar al tema."""
    from karaoke.config import ffmpeg_exe
    from karaoke.localfile import import_file, import_video, probe

    src, d = tmp_path / "La Banda - Tema.mov", tmp_path / "song"
    d.mkdir()
    subprocess.run([ffmpeg_exe(), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10:duration=2", "-f", "lavfi",
                    "-i", "sine=frequency=440:duration=2", "-c:v", "mpeg4", "-c:a", "aac", str(src)], check=True)
    meta = import_file(src, d, src.name, video=False)
    assert meta["wants_video"] and not meta["video"] and meta["has_cover"] and meta["audio"] == "audio.m4a"
    assert not list(d.glob("video.*"))
    out = import_video(src, d)
    assert out == d / "video.mp4" and probe(out)["video"] == "h264" and not (d / "video.tmp").exists()
    out.unlink()
    assert import_file(src, d, src.name)["video"] == "video.mp4"  # como siempre
    tone(tmp_path / "x.wav", 440)
    assert import_video(tmp_path / "x.wav", d) is None and not import_file(tmp_path / "x.wav", d, video=False)["wants_video"]
