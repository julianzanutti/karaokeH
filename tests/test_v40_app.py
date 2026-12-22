"""4.0: la cola, la sala y la lista de temas de la aplicación (sin ventana, sin cerebro y sin placa de sonido)."""
from __future__ import annotations

import pytest

from test_v40_escenario import app, begin, run, spin  # noqa: F401
from karaoke.app import nucleo as N


def room(**more):
    return {"type": "room", "now": None, "queue": [], "options": {}, "mics": [], "ranking": [], "recent": [], "boot": "a1", **more}


def turn(app, qid, sid=1, players=(), **more):
    return {"qid": qid, "mode": "solo", "song": app.songs_by_id[sid], "players": [p["id"] for p in players],
            "players_info": list(players), **more}


@pytest.fixture()
def desk(app, monkeypatch):  # noqa: F811
    app.out = []
    monkeypatch.setattr(app.room, "send", app.out.append)
    app.room.ok = True
    app._message(room())
    app.songs_by_id[2] = {**app.songs_by_id[1], "id": 2, "title": "Otro", "track": "Otro", "artist": "Zeta", "status": "separating",
                          "done": 0, "progress": 0.2}
    app.model.reset()
    return app


def test_new_singer_from_a_phone_keeps_their_name(desk):
    zoe = {"id": 99, "name": "Zoe", "avatar": "Z", "color": "#0f0"}
    desk._message(room(now=turn(desk, 5, players=[zoe])))
    assert desk.player(99)["name"] == "Zoe"
    spin(desk, lambda: desk.stage.state != "off")
    assert desk.stage.players[0]["name"] == "Zoe"


def test_queue_song_starts_when_it_gets_ready(desk):
    ups = []
    desk.upNext.connect(ups.append)
    desk.setIdle(True)
    desk._message(room(queue=[turn(desk, 7, 2)]))
    assert not ups
    desk.nextInQueue()
    assert not desk.out and "preparando" in desk.toasts[-1]
    desk._message({"type": "song", "song": {**desk.songs_by_id[2], "progress": 0.7}})
    assert desk._room_view()["queue"][0]["song"]["progress"] == 0.7
    desk.setDialogs(True)
    desk._message({"type": "song", "song": {**desk.songs_by_id[2], "status": "ready"}})
    assert not ups  # hay una ventana abierta: espera
    desk.setDialogs(False)
    assert ups and ups[-1]["title"] == "Otro"
    desk._auto_go()
    desk.nextInQueue()  # el segundo toque no se come un tema
    assert desk.out == [{"type": "next"}]


def test_brain_restart_does_not_cut_the_song(desk):
    begin(desk)
    desk.stage.last_qid = 1
    desk._message(room(now=turn(desk, 1)))
    run(desk, 1)
    desk._message(room(boot="b2"))
    assert desk.out[-1]["type"] == "play_now" and desk.stage.state == "playing"
    desk._message(room(boot="b2"))  # llegó otra cosa antes de la respuesta
    assert desk.stage.state == "playing"
    desk._message(room(boot="b2", now=turn(desk, 88)))
    assert desk.stage.state == "playing" and desk.stage.item["qid"] == 88
    desk._message(room(boot="b2"))  # ahora sí: lo pararon
    assert desk.stage.state == "off"


def test_filters(desk):
    desk._message({"type": "song", "song": {**desk.songs_by_id[2], "progress": 0.3}})
    v = desk.view_model
    v.show("wip", "")
    assert v.rowCount() == 1 == desk.wipCount
    v.show("all", "zeta")
    assert v.rowCount() == 1 and v.idAt(0) == 2
    desk.songs_by_id[1]["options"] = {"state": "casi"}
    v.show("learn", "")
    assert v.rowCount() == 1 and v.idAt(0) == 1


def test_list_plays_with_its_own_key(desk):
    desk.local.update(app_mode="ensayo", instrument="bajo")
    desk.songs_by_id[1]["options"] = {"ensayo": {"bajo": {"key": 1, "tempo": 0.7, "capo": 0, "metronome": True}}}
    s = desk.lobby.setup_for(turn(desk, 1, from_list={"id": 1, "pos": 0, "key": -3, "tempo": None, "note": ""}))
    assert (s["instrument"], s["key"], s["tempo"], s["metronome"]) == ("bajo", -3, 0.7, True)
    assert [x["source"] for x in s["slots"]] == ["none"] and "mic" not in s  # nadie pidió grabarse: el micrófono no se abre
    s = desk.lobby.setup_for(turn(desk, 1))  # anotado desde un celular: se canta
    assert (s["instrument"], s["key"]) == ("voz", 0)


def test_phone_changes_the_key(desk):
    begin(desk)
    desk._message({"type": "control", "action": "key_step", "value": -1})
    assert desk.stage.toneKey == -1 and desk.toasts[-1] == "Tono -1"
    desk._message({"type": "control", "action": "tempo_step", "value": 0.05})
    assert desk.toasts[-1] == "Velocidad 105 %"


def test_words():
    assert N.spell_time(130) == "2 min" and N.spell_time(3700) == "1 h 2 min" and N.ago("x") == ""
