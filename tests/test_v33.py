"""3.3: género de los temas y "cantar ahora" desde el celular."""
from pathlib import Path


def test_genre_by_artist():
    from karaoke import generos

    assert generos.by_artist("Los Palmeras") == "Cumbia"
    assert generos.by_artist("La Mona Jiménez") == "Cuarteto"
    assert generos.by_artist("Luck Ra & BM") == "Cuarteto"
    assert generos.by_artist("Diego Torres & Juan Luis Guerra") == "Pop latino"
    assert generos.by_artist("Rocío Dúrcal") == "Ranchera"
    assert generos.by_artist("Banda Desconocida") == ""


def test_play_now_and_genre(tmp_path):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.server import create_app

    app = create_app(Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "models"), start_worker=False)
    with TestClient(app) as c:
        a = c.post("/api/songs", json={"input": "https://www.youtube.com/watch?v=T_FkEw27XJ0"}).json()["song"]["id"]
        b = c.post("/api/songs", json={"input": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}).json()["song"]["id"]
        assert c.patch(f"/api/songs/{a}", json={"genre": "Cumbia"}).json()["genre"] == "Cumbia"
        assert c.get("/api/songs?q=cumbia").json()[0]["id"] == a  # se busca también por género
        p = c.post("/api/players", json={"name": "Marisa"}).json()
        app.state.db.update_song(a, status="ready")
        with c.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "room"
            # nada sonando: va primera y la tele la arranca sola (nunca le pisa la pantalla a nadie)
            ws.send_json({"type": "play", "song_id": a, "player_id": p["id"], "players": [p["id"]]})
            assert "unos segundos" in ws.receive_json()["text"]
            st = ws.receive_json()
            assert st["now"] is None and [q["song_id"] for q in st["queue"]] == [a]
            ws.send_json({"type": "next"})  # lo que hace la tele al terminar el aviso de 5 s
            st = ws.receive_json()
            assert st["now"]["song_id"] == a and st["now"]["player"]["name"] == "Marisa"
            # ya suena algo: queda primera en la cola, con aviso
            ws.send_json({"type": "enqueue", "song_id": b})
            ws.receive_json()
            ws.send_json({"type": "play", "song_id": a, "players": [p["id"]]})
            assert ws.receive_json()["type"] == "notice"
            st = ws.receive_json()
            assert [q["song_id"] for q in st["queue"]] == [a, b]
            ws.send_json({"type": "enqueue", "song_id": b, "first": True})
            st = ws.receive_json()
            assert [q["song_id"] for q in st["queue"]] == [b, a, b]


def test_gpu_keeps_reserve(monkeypatch):
    from karaoke.gpu import Gpu, NoRoom

    g = Gpu(reserve_gb=4)
    g.on = True
    state = {"free": 5.0, "loaded": {"whisper", "banda", "voz"}}
    sizes = {"whisper": 4.3, "banda": 2.0, "voz": 2.5}
    monkeypatch.setattr(Gpu, "free_gb", staticmethod(lambda: state["free"]))
    monkeypatch.setattr(Gpu, "_empty", staticmethod(lambda: None))

    def drop(n):
        state["loaded"].discard(n)
        state["free"] += sizes[n]

    g.loaded = lambda: set(state["loaded"])
    g.unloaders = {n: (lambda n=n: drop(n)) for n in sizes}
    g.job()
    assert g.ensure("voz")  # voz cargada: necesita 4 + 2.2 libres -> saca Whisper primero
    assert "whisper" not in state["loaded"] and "voz" in state["loaded"] and state["free"] >= 6.2
    state["free"] = 4.5
    assert not g.ensure("coros", wait=0)  # precargar sin lugar: no se toca el margen ni se espera
    # el problema del 19/12: banda (ya terminada) no puede frenar a coros en el mismo tema
    state.update(free=6.0, loaded={"banda"})
    g.ensure("banda")
    assert g.ensure("coros") and "banda" not in state["loaded"]
    state.update(free=4.5, loaded=set())  # no hay nada nuestro para sacar: la usa otro programa
    try:
        g.ensure("coros", wait=0.01)
        raise AssertionError("tenía que esperar y rendirse")
    except NoRoom:
        pass


def test_song_retries_three_times(tmp_path, monkeypatch):
    import time

    import karaoke.pipeline as P
    from karaoke.config import Settings
    from karaoke.db import DB

    monkeypatch.setattr(P, "WAIT", [0.01, 0.01, 0.01])
    s = Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m")
    s.ensure_dirs()
    db = DB(s.db_path)
    sid, _ = db.add_song("https://www.youtube.com/watch?v=T_FkEw27XJ0", "T_FkEw27XJ0")
    pl = P.Pipeline(s, db)
    retried = []
    monkeypatch.setattr(pl, "_retry", lambda job, sid, kw: retried.append(job))

    def boom(_sid):
        raise RuntimeError("se cortó internet")

    pl.order = [sid]
    for k in range(3):
        before = time.time()
        pl._guarded("fetch", sid, boom, sid)
        assert db.get_song(sid)["status"] == "queued" and f"({k + 2} de 4)" in db.get_song(sid)["stage"]
        assert pl._not_before[sid] >= before and sid in pl.order  # desde la 3.4 espera en la cola, sin timer
    assert retried == []
    pl._guarded("fetch", sid, boom, sid)  # cuarto intento: ahora sí queda con error
    song = db.get_song(sid)
    assert song["status"] == "error" and "4 intentos" in song["error"]
    assert str(sid) not in pl._tries  # si se reintenta a mano, vuelve a tener 4


def test_only_one_brain(tmp_path):
    import subprocess
    import sys

    from karaoke.__main__ import only_one

    assert only_one(tmp_path)
    code = "import sys; from pathlib import Path; from karaoke.__main__ import only_one; sys.exit(0 if only_one(Path(sys.argv[1])) else 4)"
    r = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=str(Path(__file__).parent.parent))
    assert r.returncode == 4  # el segundo no puede


def test_tono_sin_rubberband():
    """Si el ffmpeg no trae rubberband (Mac), el filtro de repuesto deja la velocidad pedida y atempo en su rango."""
    import re

    from karaoke.variants import simple_filter

    for key in (-6, -1, 0, 3, 6):
        for tempo in (0.5, 0.8, 1.0, 1.25):
            p = 2 ** (key / 12)
            f = simple_filter(p, tempo)
            rate = float(re.search(r"asetrate=([\d.]+)", f)[1]) / 44100
            ts = [float(x) for x in re.findall(r"atempo=([\d.]+)", f)]
            assert all(0.5 <= t <= 2.0 for t in ts)
            total = rate
            for t in ts:
                total *= t
            assert abs(total - tempo) < 1e-3 and abs(rate - p) < 1e-3
