"""Pruebas sin internet ni GPU: letras, alineación, títulos de YouTube, base de datos y API."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from karaoke import lyrics as L  # noqa: E402
from karaoke.align import align_lyrics, align_tokens, lines_from_words  # noqa: E402
from karaoke.db import DB  # noqa: E402
from karaoke.youtube import split_title, youtube_id  # noqa: E402

LRC = """[ar:Alguien]
[00:12.50]hola que tal
[00:15.00][01:15.00]este es el coro
[00:18.20]
[00:20.00]chau
"""


def test_parse_lrc_multiple_stamps_and_tags():
    lines = L.parse_lrc(LRC)
    texts = [ln["text"] for ln in lines]
    assert texts == ["hola que tal", "este es el coro", "", "chau", "este es el coro"]
    assert lines[0]["start"] == pytest.approx(12.5)
    assert lines[-1]["start"] == pytest.approx(75.0)


def test_parse_lrc_word_level_tags_are_removed():
    lines = L.parse_lrc("[00:01.00]<00:01.00>hola <00:01.50>mundo")
    assert lines[0]["text"] == "hola mundo"


def test_norm_strips_accents_and_punctuation():
    assert L.norm("¡Canción, Ñandú!") == "cancion nandu"


@pytest.mark.parametrize("url,expected", [
    ("https://www.youtube.com/watch?v=T_FkEw27XJ0", "T_FkEw27XJ0"),
    ("https://youtu.be/T_FkEw27XJ0?si=abc", "T_FkEw27XJ0"),
    ("https://www.youtube.com/shorts/T_FkEw27XJ0", "T_FkEw27XJ0"),
    ("https://music.youtube.com/watch?v=T_FkEw27XJ0&list=RD", "T_FkEw27XJ0"),
    ("T_FkEw27XJ0", "T_FkEw27XJ0"),
    ("soda stereo musica ligera", None),
])
def test_youtube_id(url, expected):
    assert youtube_id(url) == expected


@pytest.mark.parametrize("title,uploader,expected", [
    ("Soda Stereo - De Música Ligera (Official Video)", "", ("Soda Stereo", "De Música Ligera")),
    ("Los Enanitos Verdes - Lamento Boliviano [HD]", "", ("Los Enanitos Verdes", "Lamento Boliviano")),
    ("Bohemian Rhapsody (Remastered 2011)", "Queen - Topic", ("Queen", "Bohemian Rhapsody")),
    ("Artista – Tema ft. Otro (Video Oficial)", "", ("Artista", "Tema")),
])
def test_split_title(title, uploader, expected):
    assert split_title(title, uploader) == expected


def test_lrclib_scoring_prefers_synced_and_matching_duration():
    cands = [
        {"trackName": "Tema", "artistName": "Artista", "duration": 300, "plainLyrics": "a"},
        {"trackName": "Tema", "artistName": "Artista", "duration": 211, "syncedLyrics": "[00:01.00]a"},
        {"trackName": "Otro", "artistName": "X", "duration": 211, "syncedLyrics": "[00:01.00]a"},
    ]
    best = max(cands, key=lambda c: L._score(c, "Artista", "Tema", 210))
    assert best is cands[1]


def test_align_tokens_handles_misheard_words():
    ref = ["yo", "te", "quiero", "mucho", "corazon"]
    hyp = ["eh", "yo", "te", "kiero", "mucho", "corazones"]
    m = align_tokens(ref, hyp)
    assert m[0] == 1 and m[1] == 2 and m[2] == 3 and m[3] == 4 and m[4] == 5


def _words(text, start, step=0.4):
    out = []
    for i, w in enumerate(text.split()):
        out.append({"w": w, "start": start + i * step, "end": start + i * step + step * 0.9, "p": 0.9})
    return out


def test_align_synced_lyrics_corrects_global_offset():
    # La letra LRC es del disco; el video tiene 7 s más de intro.
    lines = [{"start": 10.0, "text": "uno dos tres cuatro"}, {"start": 14.0, "text": "cinco seis siete"},
             {"start": 18.0, "text": "ocho nueve diez"}, {"start": 22.0, "text": "once doce trece"}]
    words = (_words("uno dos tres cuatro", 17.0) + _words("cinco seis siete", 21.0)
             + _words("ocho nueve diez", 25.0) + _words("once doce trece", 29.0))
    out, info = align_lyrics(lines, words, synced=True, song_end=40)
    assert info["offset"] == pytest.approx(7.0, abs=0.01)
    assert out[0]["start"] == pytest.approx(17.0, abs=0.01)
    assert out[1]["words"][1]["start"] == pytest.approx(21.4, abs=0.01)
    for ln in out:
        assert ln["end"] > ln["start"]
        assert all(w["end"] >= w["start"] for w in ln["words"])


def test_align_plain_lyrics_gets_times_from_whisper_and_fills_gaps():
    lines = [{"start": None, "text": "hola mundo lindo"}, {"start": None, "text": "zzz qqq"},
             {"start": None, "text": "chau mundo cruel"}]
    words = _words("hola mundo lindo", 5.0) + _words("chau mundo cruel", 12.0)
    out, info = align_lyrics(lines, words, synced=False, song_end=20)
    assert out[0]["start"] == pytest.approx(5.0, abs=0.01)
    assert out[2]["start"] == pytest.approx(12.0, abs=0.01)
    assert out[0]["end"] <= out[1]["start"] <= out[2]["start"]  # la línea sin reconocer va en el hueco
    starts = [ln["start"] for ln in out]
    assert starts == sorted(starts)


def test_align_synced_with_inconsistent_timing_retimes():
    lines = [{"start": t, "text": f"linea {n} palabra{n}"} for n, t in enumerate([5, 10, 15, 20, 25])]
    starts = [5, 30, 12, 50, 70]  # nada que ver con el LRC: otra versión del tema
    words = []
    for n, t in enumerate(starts):
        words += _words(f"linea {n} palabra{n}", t)
    words.sort(key=lambda w: w["start"])
    out, info = align_lyrics(lines, words, synced=True, song_end=80)
    assert info["mode"] == "retimed"


def test_lines_from_words_splits_on_silence():
    words = _words("a b c", 1.0) + _words("d e", 5.0)
    out = lines_from_words(words)
    assert [ln["text"] for ln in out] == ["a b c", "d e"]


def test_fill_line_ends_and_distribute():
    lines = [{"start": 1.0, "text": "hola que tal", "end": None}, {"start": 3.0, "text": "bien", "end": None}]
    L.fill_line_ends(lines, 10)
    assert lines[0]["end"] <= 3.0
    assert lines[0]["words"][0]["start"] == 1.0
    assert lines[0]["words"][-1]["end"] == pytest.approx(lines[0]["end"], abs=0.01)


def test_db_songs_players_favorites_scores(tmp_path):
    db = DB(tmp_path / "k.db")
    sid, created = db.add_song("https://youtu.be/abcdefghijk", "abcdefghijk")
    assert created
    sid2, created2 = db.add_song("https://youtu.be/abcdefghijk", "abcdefghijk")
    assert sid2 == sid and not created2
    db.update_song(sid, artist="Soda Stereo", track="Música Ligera", status="ready")
    assert db.list_songs("soda ligera")[0]["id"] == sid
    assert db.list_songs("nada") == []
    p = db.get_or_create_player("José")
    assert db.get_or_create_player("josé")["id"] == p["id"]
    db.set_favorite(p["id"], sid, True)
    assert db.list_songs(player_id=p["id"], favorites_only=True)[0]["my_favorite"] == 1
    db.add_score(sid, p["id"], 8000)
    db.add_score(sid, p["id"], 6000)
    r = db.ranking()
    assert r[0]["total"] == 14000 and r[0]["best"] == 8000
    with pytest.raises(ValueError):
        db.update_song(sid, hack="x")


def test_api_and_room(tmp_path):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.server import create_app

    s = Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "models")
    app = create_app(s, start_worker=False)
    with TestClient(app) as c:
        assert c.get("/m").status_code == 200
        assert c.get("/static/m.js").status_code == 200
        r = c.post("/api/songs", json={"input": "https://www.youtube.com/watch?v=T_FkEw27XJ0"})
        assert r.status_code == 200 and r.json()["created"]
        sid = r.json()["song"]["id"]
        assert c.post("/api/songs", json={"input": "https://vimeo.com/123"}).status_code == 400
        p = c.post("/api/players", json={"name": "Tomás"}).json()
        app.state.db.update_song(sid, status="ready")
        # rutas peligrosas no salen de la carpeta de la canción
        assert c.get(f"/media/{sid}/../../karaoke.db").status_code == 404
        with c.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "room"
            ws.send_json({"type": "enqueue", "song_id": sid, "player_id": p["id"]})
            st = ws.receive_json()
            assert st["queue"][0]["player"]["name"] == "Tomás"
            ws.send_json({"type": "next"})
            st = ws.receive_json()
            assert st["now"]["song_id"] == sid and st["queue"] == []
            ws.send_json({"type": "options", "options": {"guide": 0.3, "evil": 1}})
            st = ws.receive_json()
            assert st["options"]["guide"] == 0.3 and "evil" not in st["options"]
        assert c.post("/api/scores", json={"song_id": sid, "player_id": p["id"], "score": 7777}).status_code == 200
        assert c.get("/api/ranking").json()[0]["total"] == 7777
        assert c.post(f"/api/songs/{sid}/offset", json={"offset": -0.35}).json()["lyrics_offset"] == -0.35
        assert c.delete(f"/api/songs/{sid}").status_code == 200
        assert c.get(f"/api/songs/{sid}").status_code == 404


def test_queue_skips_songs_not_ready(tmp_path):
    from karaoke.server import Room

    room = Room()
    room.add(1, None)
    room.add(2, None)
    assert room.pop_next(lambda sid: sid == 2)["song_id"] == 2
    assert [q["song_id"] for q in room.queue] == [1]


# ---------------- tanda 2: ajustes, títulos, alineación forzada ----------------
@pytest.mark.parametrize("title,uploader,expected", [
    ("Flight 956 (Porco Rex) - Indio Solari y LFDAA", "Indio Solari", ("Indio Solari", "Flight 956")),
    ("El cantante tímido (Episodio 5) - Cuentos de invierno - Indio Solari", "Indio Solari Oficial",
     ("Indio Solari", "El cantante tímido")),
])
def test_split_title_track_first_channels(title, uploader, expected):
    assert split_title(title, uploader) == expected


def test_channel_links_are_not_videos():
    from karaoke.youtube import not_a_video

    assert youtube_id("https://www.youtube.com/channel/UCzq3uuDGcVabcdefghijklm") is None
    assert not_a_video("https://www.youtube.com/@IndioSolariOficial")
    assert not not_a_video("https://www.youtube.com/watch?v=T_FkEw27XJ0")


def test_prefs_validate_and_persist(tmp_path):
    from karaoke.config import Settings
    from karaoke.prefs import Prefs

    s = Settings(data_dir=tmp_path, models_dir=tmp_path)
    p = Prefs(s)
    p.update({"lyrics_size": 5, "separation": "rapida", "monitor": False, "max_height": "720"})
    assert p["lyrics_size"] == 1.8 and p["max_height"] == 720 and s.separation == "rapida"
    for bad in ({"nope": 1}, {"separation": "turbo"}, {"monitor": "si"}, {"highlight": "rojo"}):
        with pytest.raises(ValueError):
            p.update(bad)
    assert Prefs(Settings(data_dir=tmp_path, models_dir=tmp_path))["monitor"] is False  # quedó guardado


def test_viterbi_ctc_finds_token_positions():
    import numpy as np

    from karaoke.ctc import romanize, viterbi

    # 3 tokens (1, 2, 3) que suenan en los cuadros 2-3, 6 y 9-10; el resto es silencio (blank = 0)
    T, V = 12, 5
    em = np.full((T, V), np.log(0.01))
    em[:, 0] = np.log(0.9)
    for t, tok in [(2, 1), (3, 1), (6, 2), (9, 3), (10, 3)]:
        em[t, :] = np.log(0.01)
        em[t, tok] = np.log(0.95)
    path = viterbi(em, [1, 2, 3])
    assert path == [(2, 3), (6, 6), (9, 10)]
    assert romanize("¡Corazón!") == "corazon" and romanize("Ñandú") == "nandu"


def test_lines_from_ctc_uses_word_times_and_fills_gaps():
    from karaoke.align import lines_from_ctc

    texts = ["hola mundo", "xyz", "chau amigo"]
    words = [
        [{"w": "hola", "start": 10.0, "end": 10.4, "conf": -0.5}, {"w": "mundo", "start": 10.5, "end": 11.0, "conf": -0.5}],
        [{"w": "xyz"}],
        [{"w": "chau", "start": 20.0, "end": 20.3, "conf": -0.2}, {"w": "amigo", "start": 20.4, "end": 21.0, "conf": -12}],
    ]
    out = lines_from_ctc(texts, words, 40)
    assert out[0]["start"] == 10.0 and out[0]["words"][1]["start"] == 10.5
    assert out[0]["end"] < out[1]["start"] < out[2]["start"] == 20.0
    assert out[2]["words"][1]["start"] >= 20.3  # palabra con poca confianza: repartida, no inventada antes


def test_api_settings_and_channel_link(tmp_path):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.server import create_app

    app = create_app(Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m"), start_worker=False)
    with TestClient(app) as c:
        assert c.get("/api/settings").json()["monitor"] is True
        assert c.post("/api/settings", json={"video_dim": 0.7}).json()["video_dim"] == 0.7
        assert c.post("/api/settings", json={"video_dim": "mucho"}).status_code == 400
        assert c.post("/api/settings", json={"_reset": True}).json()["video_dim"] == 0.45
        r = c.post("/api/songs", json={"input": "https://www.youtube.com/@IndioSolariOficial"})
        assert r.status_code == 400 and "canal" in r.json()["detail"]
        assert c.get("/api/storage").json()["count"] == 0
