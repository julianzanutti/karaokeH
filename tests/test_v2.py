"""Pruebas de la 2.0 (sin internet ni GPU): base que se actualiza sola, modos de juego en la sala, edición de
temas, letra con partes de dueto, puntajes por actuación, archivos propios, tono/velocidad y celulares-micrófono."""
from __future__ import annotations

import sqlite3
import struct
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from karaoke.db import DB, SCHEMA  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.server import create_app

    s = Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "models")
    app = create_app(s, start_worker=False)
    with TestClient(app) as c:
        c.app_ = app
        yield c


def ffmpeg() -> str:
    from karaoke.config import ffmpeg_exe

    return ffmpeg_exe()


def test_db_from_v1_gets_new_columns_and_avatars(tmp_path):
    p = tmp_path / "old.db"
    con = sqlite3.connect(p)
    con.executescript(SCHEMA)  # base de la 1.0, sin las columnas nuevas
    con.execute("INSERT INTO players (name, color, created_at) VALUES ('José', '#ff3d7f', 0)")
    con.execute("INSERT INTO songs (url, youtube_id, title, created_at) VALUES ('u', 'abcdefghijk', 't', 0)")
    con.execute("INSERT INTO scores (song_id, player_id, score, created_at) VALUES (1, 1, 5000, 0)")
    con.commit()
    con.close()
    db = DB(p)
    song = db.get_song(1)
    assert song["options"] == {} and song["duet"] == 0 and song["source"] == "youtube"
    assert db.get_player(1)["avatar"]  # se le asignó un ícono
    assert db.ranking()[0]["total"] == 5000  # los puntajes viejos siguen
    db.add_score(1, 1, 8000, mode="versus", difficulty="dificil", perf="x", details={"accuracy": 90})
    assert db.song_scores(1)[0]["score"] == 8000 and db.song_scores(1)[0]["mode"] == "versus"
    DB(p)  # abrirla de nuevo no rompe nada


def test_room_modes_and_players():
    from karaoke.server import Room

    room = Room()
    it = room.add(1, None, players=[3, 3, 4, 5, 6, 7], mode="versus")
    assert it["players"] == [3, 4, 5, 6] and it["mode"] == "versus"  # sin repetidos, máximo 4
    assert room.add(2, 3, mode="duo")["mode"] == "solo"  # un dueto de uno solo es solo
    assert room.add(3, None, players=["x", 9], mode="hack")["mode"] == "solo" and room.queue[-1]["players"] == [9]
    assert room.add(4, 7)["player_id"] == 7  # la forma de la 1.0 sigue andando


def test_edit_song_options_and_lyrics_parts(client):
    c = client
    sid = c.post("/api/songs", json={"input": "https://youtu.be/T_FkEw27XJ0"}).json()["song"]["id"]
    s = c.patch(f"/api/songs/{sid}", json={"artist": "  Soda   Stereo ", "options": {"key": 9, "tempo": 0.42, "start": 12.345,
                                                                                  "evil": 1, "part_names": ["Gus", "Zeta", "x"]}}).json()
    assert s["artist"] == "Soda Stereo"
    assert s["options"] == {"key": 6, "tempo": 0.5, "start": 12.35, "part_names": ["Gus", "Zeta"]}
    s = c.patch(f"/api/songs/{sid}", json={"options": {"key": None, "tempo": 1.1}}).json()
    assert s["options"] == {"tempo": 1.1, "start": 12.35, "part_names": ["Gus", "Zeta"]}  # null = vuelve a lo original
    lines = [{"text": "hola  que tal", "start": 5, "end": 7, "words": [{"w": "hola", "start": 5, "end": 5.5}], "part": "a"},
             {"text": "chau", "start": 8, "end": 9, "words": [], "part": "b"},
             {"text": "", "start": 10, "end": 11, "words": []},
             {"text": "juntos", "start": 1, "end": 2, "words": [], "part": "zz"}]
    data = c.put(f"/api/songs/{sid}/lyrics", json={"lines": lines}).json()
    assert [ln["text"] for ln in data["lines"]] == ["juntos", "hola que tal", "chau"]  # ordenadas, sin vacías
    assert "part" not in data["lines"][0] and data["lines"][1]["part"] == "a"
    assert c.get(f"/api/songs/{sid}").json()["duet"] == 1
    assert c.get(f"/api/songs?q=soda").json()[0]["duet"] == 1
    assert c.put(f"/api/songs/{sid}/lyrics", json={"lines": "nada"}).status_code == 400


def test_scores_per_performance_and_ranking(client):
    c = client
    sid = c.post("/api/songs", json={"input": "https://youtu.be/T_FkEw27XJ0"}).json()["song"]["id"]
    a = c.post("/api/players", json={"name": "Ana"}).json()
    b = c.post("/api/players", json={"name": "Beto"}).json()
    r = c.post("/api/scores", json={"song_id": sid, "mode": "versus", "results": [
        {"player_id": a["id"], "score": 8000, "difficulty": "dificil", "details": {"accuracy": 91, "evil": [1]}},
        {"player_id": b["id"], "score": 99999},
        {"player_id": None, "score": 100}]}).json()
    assert r["best_before"] == 0 and len(r["ids"]) == 3
    top = c.get(f"/api/songs/{sid}/scores").json()
    assert top[0]["score"] == 10000 and top[0]["name"] == "Beto"  # se recorta a 10000
    assert {x["name"] for x in c.get("/api/ranking?all_time=true").json()} == {"Ana", "Beto"}
    assert c.post("/api/scores", json={"song_id": sid, "player_id": a["id"], "score": 5}).json()["best_before"] == 10000
    assert c.get("/api/songs").json()[0]["best_name"] == "Beto"


def test_players_edit_and_delete(client):
    c = client
    a = c.post("/api/players", json={"name": "Ana"}).json()
    c.post("/api/players", json={"name": "Beto"})
    assert a["avatar"]
    assert c.patch(f"/api/players/{a['id']}", json={"name": "Beto"}).status_code == 400  # nombre repetido
    p = c.patch(f"/api/players/{a['id']}", json={"name": "Anita", "avatar": "🦄", "color": "#123456"}).json()
    assert (p["name"], p["avatar"], p["color"]) == ("Anita", "🦄", "#123456")
    assert c.delete(f"/api/players/{a['id']}").status_code == 200
    assert [x["name"] for x in c.get("/api/players").json()] == ["Beto"]


def test_upload_local_file(client, tmp_path):
    c = client
    assert c.post("/api/upload?name=virus.exe", content=b"x" * 5000).status_code == 400
    assert c.post("/api/upload?name=vacio.mp3", content=b"").status_code == 400
    assert c.get("/api/songs").json() == []  # los fallidos no quedan en el catálogo
    r = c.post("/api/upload?name=Banda%20-%20Tema.mp3&artist=Otra", content=b"ID3" + b"\0" * 4000)
    assert r.status_code == 200
    song = r.json()["song"]
    assert song["source"] == "file" and song["url"] == "file:Banda - Tema.mp3" and song["options"] == {"_artist": "Otra"}
    d = c.app_.state.settings.song_dir(song["id"])
    assert (d / "source.mp3").stat().st_size == 4003


def test_localfile_import_reads_tags_and_name(tmp_path):
    from karaoke.localfile import import_file

    src = tmp_path / "03 - Los Pibes - Mi Canción.wav"
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(src)], check=True)
    out = tmp_path / "song"
    out.mkdir()
    meta = import_file(src, out, src.name)
    assert (meta["artist"], meta["track"]) == ("Los Pibes", "Mi Canción")
    assert abs(meta["duration"] - 2) < 0.1 and (out / "audio.m4a").exists() and not meta["video"]
    tagged = tmp_path / "x.mp3"
    subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-metadata",
                    "title=Tema Lindo", "-metadata", "artist=La Banda", str(tagged)], check=True)
    meta = import_file(tagged, out, "cualquier cosa.mp3")
    assert (meta["artist"], meta["track"]) == ("La Banda", "Tema Lindo")


def test_variants_key_and_tempo(tmp_path):
    from karaoke.variants import drop, make_variant, normalize, variant_name

    assert normalize(9, 2) == (6, 1.3) and normalize(-2.4, 0.934) == (-2, 0.93)
    assert variant_name(-2, 0.95) == "v_k-2_t95"
    stems = tmp_path / "stems"
    stems.mkdir()
    for name, f in (("vocals", 440), ("drums", 100), ("bass", 110), ("other", 330)):
        subprocess.run([ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={f}:duration=2",
                        str(stems / f"{name}.flac")], check=True)
    assert make_variant(stems, 0, 1) == "stems"
    rel = make_variant(stems, 2, 1)
    assert rel.startswith("stems/v_k+2_t100.") and len(list((tmp_path / rel).glob("*.flac"))) == 4
    rel2 = make_variant(stems, 0, 0.8)  # más lento: dura más
    import soundfile as sf

    assert sf.info(str(tmp_path / rel2 / "vocals.flac")).duration > 2.3
    assert make_variant(stems, 2, 1, only=["bass"]) != rel  # cada pedido en su carpeta: la borra quien la pidió
    assert drop(stems) == 3 and len(list(stems.iterdir())) == 4  # quedan las pistas y nada más


def test_phone_mic_relay(client):
    c = client
    p = c.post("/api/players", json={"name": "Celu"}).json()
    with c.websocket_connect("/ws") as tv, c.websocket_connect("/ws") as phone, c.websocket_connect("/ws") as mic:
        for w in (tv, phone, mic):
            assert w.receive_json()["type"] == "room"
        tv.send_json({"type": "hello", "role": "tv"})
        phone.send_json({"type": "hello", "role": "phone"})
        mic.send_json({"type": "hello", "role": "mic", "player_id": p["id"]})
        ok = mic.receive_json()
        assert ok["type"] == "mic_ok"
        st = tv.receive_json()
        assert st["mics"][0]["name"] == "Celu"
        phone.receive_json()
        mic.receive_json()  # estado de la sala
        # el sonido del celular llega a la pantalla tal cual, con el número de micrófono adelante
        pcm = struct.pack("<I", 48000) + b"\x01\x02" * 480
        mic.send_bytes(pcm)
        assert tv.receive_bytes() == struct.pack("<I", int(ok["id"][1:])) + pcm
        phone.send_bytes(pcm)  # un celular que no es micrófono no puede mandar sonido
        mic.send_bytes(b"corto")
        tv.send_json({"type": "to_mic", "id": ok["id"], "data": {"turn": True, "type": "x"}})
        assert mic.receive_json() == {"turn": True, "type": "tv"}
        # al celular común no le llega el sonido (no se le gasta el wifi)
        phone.send_json({"type": "hello", "role": "phone"})
    with c.websocket_connect("/ws") as tv2:
        assert tv2.receive_json()["mics"] == []  # el micrófono se fue al cerrarse


def test_play_now_keeps_setup_and_queue_modes(client):
    c = client
    sid = c.post("/api/songs", json={"input": "https://youtu.be/T_FkEw27XJ0"}).json()["song"]["id"]
    a = c.post("/api/players", json={"name": "Ana"}).json()["id"]
    b = c.post("/api/players", json={"name": "Beto"}).json()["id"]
    with c.websocket_connect("/ws") as ws:
        ws.receive_json()
        ws.send_json({"type": "hello", "role": "tv"})
        ws.send_json({"type": "enqueue", "song_id": sid, "players": [a, b], "mode": "duo"})
        q = ws.receive_json()["queue"][0]
        assert q["mode"] == "duo" and [p["name"] for p in q["players_info"]] == ["Ana", "Beto"]
        setup = {"mode": "versus", "slots": [{"player_id": a, "source": "dev:default:L"}], "key": -2}
        ws.send_json({"type": "play_now", "song_id": sid, "players": [a, b], "mode": "versus", "setup": setup})
        now = ws.receive_json()["now"]
        assert now["mode"] == "versus" and now["setup"]["key"] == -2


def test_voice_settings(client):
    c = client
    s = c.get("/api/settings").json()
    assert s["autotune"] == "off" and s["anti_feedback"] is True and s["phone_audio"] is True
    s = c.post("/api/settings", json={"autotune": "soft", "noise_gate": 3}).json()
    assert s["autotune"] == "soft" and s["noise_gate"] == 1.0
    assert c.post("/api/settings", json={"autotune": "robot"}).status_code >= 400
