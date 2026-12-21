"""Pruebas de la 3.6: correcciones del músico, formas de guitarra, partes sin cifrado, repetición con subida de
velocidad, exportación para sampler, MP3 y PDF, y los arreglos."""
from __future__ import annotations

import json
import os
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from karaoke import correcciones as C  # noqa: E402
from karaoke import teoria as T  # noqa: E402
from karaoke.app import musico as M  # noqa: E402

BEATS = [round(i * 0.5, 3) for i in range(80)]


def data() -> dict:
    segs = [{"t": i * 2.0, "e": i * 2.0 + 2, "n": n} for i, n in enumerate(["C", "Am", "F", "G"] * 5)]
    return {"bpm": 120.0, "beats": BEATS, "downbeat": 0, "key": "C", "chords": segs, "sheet": None}


def test_edits_meter_shift_and_pulse():
    d = data()
    e = C.apply_edits(d, {"meter": 3, "shift": 4})
    assert (e["meter"], e["downbeat"]) == (3, 1) and d["downbeat"] == 0
    assert C.apply_edits(d, {"pulse": 2})["beats"][:3] == [0, 0.25, 0.5]
    half = C.apply_edits(d, {"pulse": 0.5})
    assert half["bpm"] == 60 and half["beats"][:3] == [0, 1, 2]
    assert C.clean_edits({"meter": 99, "shift": float("nan"), "all": {"x": "y"}, "at": [{"t": -1, "n": "C"}]}) == {}
    ch = M.Chords(e)
    assert ch.meter == 3 and ch.bars()[:3] == [0.5, 2.0, 3.5] and ch.beat_at(0.6)[0] == 0


def test_replace_one_and_all():
    d = data()
    ed = C.replace(d, {}, 2.0, "Dm", False)
    names = [s["n"] for s in C.apply_edits(d, ed)["chords"]]
    assert names[:6] == ["C", "Dm", "F", "G", "C", "Am"]
    ed = C.replace(d, ed, 0.0, "Cmaj7", True)
    names = [s["n"] for s in C.apply_edits(d, ed)["chords"]]
    assert names[:5] == ["Cmaj7", "Dm", "F", "G", "Cmaj7"] and "C" not in names
    ed = C.replace(d, ed, 0.0, "Em", True)  # corregir lo ya corregido
    names = [s["n"] for s in C.apply_edits(d, ed)["chords"]]
    assert names[0] == names[4] == "Em"


def test_real_bpm():
    beats = [round(0.3 + i * 60 / 125 + (0.01 if i % 2 else -0.01), 3) for i in range(300)]
    assert abs(C.real_bpm(beats, 127.3) - 125) < 0.05
    assert C.real_bpm(beats[:10], 127.3) == 127.3


TUNING = [40, 45, 50, 55, 59, 64]


@pytest.mark.parametrize("q", sorted({*T.SHAPE_E, *T.SHAPE_A}))
def test_guitar_shapes_are_the_chord(q):
    """Toda forma tiene solo notas del acorde, con la tercera y la quinta alterada cuando las lleva."""
    for root in range(12):
        sym = T.name(root, q)
        frets = T.guitar(sym)["frets"]
        base = T.guitar(sym).get("base", 1)
        got = {(TUNING[i] + f - root) % 12 for i, f in enumerate(frets) if f >= 0}
        want = {(p) % 12 for p in T.QUALITY[q]}
        assert got <= want, (sym, frets, base, got, want)
        need = {0} | ({3, 4} & want if q not in ("11", "9sus4", "13") else set()) | ({6, 8} & want)
        assert need <= got, (sym, frets, got, want)
        assert max(f for f in frets) - min([f for f in frets if f > 0] or [0]) <= 4


def test_easy_capo():
    assert T.easy_capo(["C", "G", "Am", "F"]) == 0
    k = T.easy_capo(["C#", "G#", "A#m", "F#"])
    assert k in (1, 4, 6)
    assert T.easy_capo([]) == 0


def lyr(times: list[tuple[float, float]]) -> list[dict]:
    return [{"start": a, "end": b, "text": f"l{i}", "words": [{"w": f"l{i}", "start": a, "end": b}]}
            for i, (a, b) in enumerate(times)]


def test_sections_from_lyrics():
    lines = lyr([(10, 12), (13, 15), (16, 18), (19, 21), (22, 24), (40, 42), (43, 45), (46, 48)])
    s = M.lyric_sections(lines, 70, {3, 4})
    assert [n for _, n in s] == ["Intro", "Estrofa 1", "Estribillo", "Instrumental", "Estrofa 2", "Final"]
    ch = M.Chords(data(), parts=s)
    a, b = ch.section_span(20.0, 70, 1.0)  # la letra corrida 1 s: la parte también
    assert (a, b) == pytest.approx((19.7, 25.0))


def test_snap_and_double_tap():
    ch = M.Chords(data())
    assert ch.snap(10.1) == 10.0 and ch.snap(500) == 500
    p = M.Practice()
    assert p.mark(10.0) == "a" and p.mark(10.2) == "short" and p.mark(12.0) == "b"


def test_trainer_and_ask():
    p = M.Practice()
    p.set_loop(1, 3)
    p.train = {"to": 1.0, "step": 0.05, "every": 2, "laps": 0}
    assert p.faster(0.7) == 0.75 and p.faster(0.98) == 1.0 and p.faster(1.0) is None
    p.ask = True
    assert not p.hush
    p.passes = 1
    assert p.hush and p.clicks(BEATS, 0, 0.0)  # con el tema callado siempre hay metrónomo
    p.set_loop(None, None)
    assert not p.ask and p.train is None


def test_clicks_meter_and_eighths():
    p = M.Practice()
    p.metro = p.eighths = True
    assert p.clicks(BEATS, 0, 0.0, ahead=1.6, meter=3) == [
        (0.0, True), (0.25, None), (0.5, False), (0.75, None), (1.0, False), (1.25, None), (1.5, True)]


def test_fair_reserve():
    from karaoke.gpu import fair_reserve

    assert fair_reserve(12, 4.0) == pytest.approx(4.0, abs=0.1)
    assert 6 - fair_reserve(6, 4.0) > 3 and fair_reserve(2, 4.0) >= 0.6 and fair_reserve(24, 4.0) == 4.0


def test_damaged_weights(tmp_path):
    from karaoke.ia.pesos import whole

    head = json.dumps({"a": {"dtype": "F32", "shape": [4], "data_offsets": [0, 16]}}).encode()
    good = struct.pack("<Q", len(head)) + head + b"\0" * 16
    f = tmp_path / "m.safetensors"
    f.write_bytes(good)
    assert whole(f)
    f.write_bytes(good[:-5])
    assert not whole(f)
    f.write_bytes(b"")
    assert not whole(f) and not whole(tmp_path / "no")


def test_real_safetensors_is_whole(tmp_path):
    import torch
    from safetensors.torch import save_file

    from karaoke.ia.pesos import whole

    save_file({"x": torch.zeros(3, 5), "y": torch.ones(2)}, str(tmp_path / "a.safetensors"), metadata={"v": "1"})
    assert whole(tmp_path / "a.safetensors")


def test_disk_full_message():
    from karaoke import pipeline as P

    assert P._disk_full(OSError(28, "No space left on device")) and P._disk_full(P.DiskFull())
    assert "disco" in P._friendly(P.DiskFull())
    assert "robot" in P._friendly(RuntimeError("Sign in to confirm you’re not a bot"))
    assert not P._disk_full(RuntimeError("otra cosa"))


def test_disk_full_does_not_retry(tmp_path, monkeypatch):
    from collections import namedtuple

    from karaoke import pipeline as P
    from karaoke.config import Settings
    from karaoke.db import DB

    s = Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m")
    s.ensure_dirs()
    db = DB(s.db_path)
    sid = db.add_song("https://www.youtube.com/watch?v=x", "x")[0]
    pl = P.Pipeline(s, db, notify=lambda m: None)
    monkeypatch.setattr(P, "_cuda_broken", lambda e: False)
    monkeypatch.setattr(P.shutil, "disk_usage", lambda p: namedtuple("U", "total used free")(1, 1, 10))
    with pytest.raises(P.DiskFull):
        pl.fetch(sid)


def test_scrub():
    from karaoke.app.nucleo import scrub

    t = scrub(f"{Path.home()}\\x.py en D:\\Mis Cosas\\a.txt de alguien@mail.com 192.168.0.14 127.0.0.1")
    assert str(Path.home()) not in t and Path.home().name not in t
    assert "alguien" not in t and "192.168" not in t and "127.0.0.1" in t


def test_clean_loops():
    from karaoke.server import clean_song_options

    o = clean_song_options({"loops": [{"n": " solo ", "a": 10, "b": 20}, {"n": "x", "a": 5, "b": 5}, "z"]})
    assert o["loops"] == [{"n": "solo", "a": 10.0, "b": 20.0}]


def _tone(path: Path, hz: float, secs: float = 3.0) -> None:
    import soundfile as sf

    t = np.arange(int(44100 * secs)) / 44100
    sf.write(path, np.stack([np.sin(2 * np.pi * hz * t)] * 2, 1) * 0.2, 44100, format="FLAC")


def _level(x: np.ndarray, sr: int, hz: float) -> float:
    n = np.arange(len(x)) / sr
    return float(abs(np.mean(x * np.exp(-2j * np.pi * hz * n))) * 2)


def test_mix_mp3(tmp_path):
    import soundfile as sf

    from karaoke import mezcla

    d = tmp_path / "stems"
    d.mkdir()
    for n, hz in {"vocals": 300, "lead": 300, "backing": 500, "drums": 700, "bass": 100, "other": 900}.items():
        _tone(d / f"{n}.flac", hz)
    out = mezcla.export(d, tmp_path / "o", "Un/o", "Tema", {"guide": 0, "drums": 0.5, "bass": 1, "other": 1, "backing": 1}, 0, 1.0)
    assert out.name.endswith("(sin voz).mp3") and "/" not in out.name and not list((tmp_path / "o").glob("*.tmp"))
    x, sr = sf.read(out)
    x = x[:, 0]
    assert _level(x, sr, 300) < 0.01 and _level(x, sr, 700) == pytest.approx(0.1, abs=0.02)
    assert _level(x, sr, 100) == pytest.approx(0.2, abs=0.03)
    with pytest.raises(RuntimeError):
        mezcla.export(d, tmp_path / "o", "", "T", dict.fromkeys(("guide", "backing", "drums", "bass", "other"), 0), 0, 1.0)


def test_chord_pdf(tmp_path):
    from PySide6.QtGui import QGuiApplication

    from karaoke.app import cifrado

    _app = QGuiApplication.instance() or QGuiApplication([])
    lines = lyr([(2, 3.8), (4.2, 5.8), (6.1, 9.0)])
    ch = M.Chords(data(), 2)
    rows = cifrado.from_lyrics(ch, lines)
    assert rows[0]["kind"] == "chords" and rows[0]["chords"][0]["n"] == "D"
    assert [c["n"] for r in rows for c in r["chords"]][:4] == ["D", "Bm", "G", "A"]
    out = cifrado.save(tmp_path / "x" / "a.pdf", "Título", "Artista", ch, lines, 0, "Consolas")
    assert out.read_bytes()[:4] == b"%PDF" and out.stat().st_size > 1500
    long = cifrado._wrap({"kind": "sung", "text": "palabra " * 30, "chords": [{"col": 100, "n": "C"}, {"col": 239, "n": "G"}]})
    assert "".join(x["text"] for x in long).strip() == ("palabra " * 30).strip()
    assert [c["n"] for x in long for c in x["chords"]] == ["C", "G"]


def test_edits_endpoint(tmp_path):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.server import create_app

    s = Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m")
    s.ensure_dirs()
    with TestClient(create_app(s)) as c:
        from karaoke.db import DB

        db = DB(s.db_path)
        sid = db.add_song("https://www.youtube.com/watch?v=x", "x")[0]
        assert c.put(f"/api/songs/{sid}/chords/edits", json={"meter": 3}).status_code == 409
        d = s.song_dir(sid)
        d.mkdir(parents=True, exist_ok=True)
        (d / "acordes.json").write_text(json.dumps(data()), encoding="utf-8")
        assert c.put(f"/api/songs/{sid}/chords/edits", json={"meter": 3, "x": 1}).json() == {"meter": 3}
        assert C.load(d)["meter"] == 3
        assert c.put(f"/api/songs/{sid}/chords/edits", json={}).json() == {} and not (d / C.EDITS).exists()


def test_sampler_export(tmp_path):
    """Una canción de juguete a 120: los loops duran compases justos y el bajo queda con su nota."""
    import soundfile as sf

    from karaoke import daw

    sr, secs = 44100, 40
    t = np.arange(sr * secs) / sr
    rng = np.random.default_rng(1)
    drums, bass = np.zeros_like(t), np.zeros_like(t)
    for i in range(secs * 2):
        a = int(i * 0.5 * sr)
        n = np.arange(int(0.2 * sr)) / sr
        hit = np.sin(2 * np.pi * 55 * n) * np.exp(-n * 25) if i % 2 == 0 else rng.normal(0, 0.5, len(n)) * np.exp(-n * 30)
        drums[a:a + len(n)] += hit * 0.7
        m = np.arange(int(0.45 * sr)) / sr
        bass[a:a + len(m)] += np.sin(2 * np.pi * (110 if i % 4 < 2 else 82.407) * m) * 0.5 * np.minimum(1, (0.45 - m) * 50)
    d = tmp_path / "song"
    (d / "stems").mkdir(parents=True)
    for n, x in {"drums": drums, "bass": bass, "other": bass * 0.5, "vocals": bass * 0.2}.items():
        sf.write(d / "stems" / f"{n}.flac", np.stack([x, x], 1), sr)
    (d / "acordes.json").write_text(json.dumps(data()), encoding="utf-8")
    out = daw.export(d, tmp_path / "out", {"artist": "A", "track": "B"}, sampler=True)
    loops = list((out / "Sampler" / "Loops").rglob("*.wav"))
    assert loops and list((out / "Sampler" / "Golpes").rglob("*.wav"))
    for p in loops:
        beats = sf.info(str(p)).duration / 0.5
        assert abs(beats / 4 - round(beats / 4)) < 0.01, (p.name, beats)
        assert b"smpl" in p.read_bytes()
    assert not list(out.rglob("*.armando"))


def test_phone_mic_keeps_its_number(tmp_path):
    """El celular que se corta y vuelve sigue siendo el mismo micrófono, aunque la conexión vieja muera después."""
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.server import create_app

    def mics(ws, want: int) -> list[dict]:
        for _ in range(30):
            m = ws.receive_json()
            if m.get("type") == "room" and len(m["mics"]) == want:
                return m["mics"]
        raise AssertionError("la sala no avisó")

    s = Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m")
    s.ensure_dirs()
    with TestClient(create_app(s)) as c:
        pid = c.post("/api/players", json={"name": "Ana"}).json()["id"]
        with c.websocket_connect("/ws") as tv:
            old, new = c.websocket_connect("/ws"), c.websocket_connect("/ws")
            old.__enter__().send_json({"type": "hello", "role": "mic", "player_id": pid})
            first = mics(tv, 1)[0]["id"]
            new.__enter__().send_json({"type": "hello", "role": "mic", "player_id": pid})
            assert mics(tv, 1)[0]["id"] == first
            old.close()
            new.send_json({"type": "options", "options": {"guide": 0.5}})
            assert mics(tv, 1)[0]["id"] == first
            new.close()
            assert mics(tv, 0) == []
            for w in (old, new):
                w.__exit__(None, None, None)


@pytest.mark.parametrize("fmt,ext", [("mp3_320", "mp3"), ("wav", "wav"), ("flac", "flac"), ("m4a", "m4a"), ("ogg", "ogg")])
def test_mix_formats(tmp_path, fmt, ext):
    import subprocess

    from karaoke import mezcla
    from karaoke.config import ffmpeg_exe

    d = tmp_path / "stems"
    d.mkdir()
    for n in ("vocals", "drums", "bass", "other"):
        _tone(d / f"{n}.flac", 200, 1.0)
    out = mezcla.export(d, tmp_path / "o", "A", "T", {}, 0, 1.0, fmt)
    assert out.suffix == "." + ext and out.stat().st_size > 2000
    r = subprocess.run([ffmpeg_exe(), "-v", "error", "-i", str(out), "-f", "null", "-"], capture_output=True, text=True)
    assert r.returncode == 0 and not r.stderr.strip()


def _prefs(tmp_path):
    from karaoke.config import Settings
    from karaoke.prefs import Prefs

    s = Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m")
    s.ensure_dirs()
    return s, Prefs(s)


def test_out_folder(tmp_path):
    from karaoke.config import out_root

    s, p = _prefs(tmp_path)
    mine = tmp_path / "Mis cosas"
    with pytest.raises(ValueError):
        p.update({"out_dir": str(mine)})
    mine.mkdir()
    p.update({"out_dir": str(mine)})
    assert out_root(p["out_dir"]) == mine and out_root("").exists()
    mine.rmdir()  # disco desenchufado: el ajuste queda y se avisa en vez de guardar en otro lado
    from karaoke.prefs import Prefs

    assert Prefs(s)["out_dir"] == str(mine)
    with pytest.raises(RuntimeError, match="No está la carpeta"):
        out_root(str(mine))


def test_ai_choices_apply(tmp_path):
    from karaoke.gpu import Gpu
    from karaoke.ia.pesos import MODELS
    from karaoke.prefs import CHOICES

    s, p = _prefs(tmp_path)
    s.device = "auto"
    p.update({"ai_voice": "voz_agil", "ai_band": "banda_ft", "ai_passes": "4", "ai_device": "cpu"})
    assert (s.ai_voice, s.ai_band, s.ai_passes, s.device) == ("voz_agil", "banda_ft", 4, "cpu")
    p.update({"ai_device": "auto"})
    assert s.device == "auto"
    s.device = "cpu"  # la Mac pasó sola al procesador: tocar otro ajuste no lo pisa
    p.update({"ui_volume": 0.4})
    assert s.device == "cpu"
    for k in ("ai_voice", "ai_backing", "ai_band"):
        assert CHOICES[k] <= set(MODELS)
    g = Gpu(4.0)
    g.on = True
    g.configure(4.0, False)
    assert g.on is True
    g.configure(1.0, True)
    assert g.on is None


def test_catalog_and_remove(tmp_path):
    from karaoke.ia import pesos

    (tmp_path / "compactos").mkdir()
    head = json.dumps({"a": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}}).encode()
    data = struct.pack("<Q", len(head)) + head + b"\0" * 4
    for n in pesos.MODELS["banda_ft"]["parts"]:
        assert not pesos.ready(tmp_path, "banda_ft")
        (tmp_path / "compactos" / f"{n}.safetensors").write_bytes(data)
    cat = {m["id"]: m for m in pesos.catalog(tmp_path, {"voz"})}
    assert cat["banda_ft"]["ready"] and cat["voz"]["used"] and not cat["voz"]["ready"] and "ft_voz" not in cat
    pesos.remove(tmp_path, "banda_ft")
    assert not pesos.ready(tmp_path, "banda_ft")


def _redo_rig(tmp_path, monkeypatch, fail=False):
    from karaoke import pipeline as P
    from karaoke import separate, sonido
    from karaoke.config import Settings
    from karaoke.db import DB

    s = Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m", separation="rapida")
    s.ensure_dirs()
    db = DB(s.db_path)
    sid = db.add_song("https://www.youtube.com/watch?v=x", "x")[0]
    d = s.song_dir(sid)
    (d / "stems" / "v_k+2_t100").mkdir(parents=True)
    for n in ("vocals", "drums", "bass", "other", "lead", "backing"):
        (d / "stems" / f"{n}.flac").write_bytes(b"viejo")
    (d / "audio.m4a").write_bytes(b"x")
    pl = P.Pipeline(s, db, notify=lambda m: None)
    monkeypatch.setattr(sonido, "decode", lambda p: np.zeros((2, 100), np.float32))
    monkeypatch.setattr(pl, "_make_pitch", lambda *a: None)

    def fast(st, mix, stems, say):
        stems.mkdir(parents=True)
        for n in ("vocals", "drums", "bass", "other"):
            (stems / f"{n}.flac").write_bytes(b"nuevo")

    def backing(st, stems, say):
        if fail:
            raise RuntimeError("se cortó")
        for n in ("lead", "backing"):
            (stems / f"{n}.flac").write_bytes(b"nuevo")

    monkeypatch.setattr(separate, "split_fast", fast)
    monkeypatch.setattr(separate, "separate_backing", backing)
    return pl, sid, d


def test_redo_stems_swaps_everything(tmp_path, monkeypatch):
    pl, sid, d = _redo_rig(tmp_path, monkeypatch)
    pl.redo_stems(sid)
    assert {p.read_bytes() for p in (d / "stems").glob("*.flac")} == {b"nuevo"}
    assert len(list((d / "stems").glob("*.flac"))) == 6
    assert not (d / "stems" / "v_k+2_t100").exists() and not (d / "stems.nuevas").exists()


def test_redo_stems_keeps_the_old_ones_if_it_fails(tmp_path, monkeypatch):
    pl, sid, d = _redo_rig(tmp_path, monkeypatch, fail=True)
    with pytest.raises(RuntimeError):
        pl.redo_stems(sid)
    assert {p.read_bytes() for p in (d / "stems").glob("*.flac")} == {b"viejo"}
    assert (d / "stems" / "v_k+2_t100").exists() and not (d / "stems.nuevas").exists()


def test_phones_do_not_see_folders_of_this_pc(tmp_path):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.server import create_app

    app = create_app(Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m"), start_worker=False)
    here, phone = TestClient(app), TestClient(app, client=("192.168.1.50", 5000))
    mine = tmp_path / "Mis cosas"
    mine.mkdir()
    with here:
        with here.websocket_connect("/ws") as a, phone.websocket_connect("/ws") as b:
            here.post("/api/settings", json={"out_dir": str(mine)}).raise_for_status()

            def settings_of(ws):
                while (m := ws.receive_json())["type"] != "settings":
                    pass
                return m["prefs"]

            assert settings_of(a)["out_dir"] == str(mine)
            seen = settings_of(b)
            assert "out_dir" not in seen and "mix_format" in seen
        assert here.get("/api/settings").json()["out_dir"] == str(mine)
        assert "out_dir" not in phone.get("/api/settings").json()
        sid = here.post("/api/songs", json={"input": "https://youtu.be/T_FkEw27XJ0"}).json()["song"]["id"]
        assert "folder" in here.get(f"/api/songs/{sid}").json()
        assert "folder" not in phone.get(f"/api/songs/{sid}").json()
        assert phone.post(f"/api/songs/{sid}/separate").status_code == 403
        assert phone.delete("/api/models/coros_gabox").status_code == 403
