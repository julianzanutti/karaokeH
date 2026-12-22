"""Pruebas de la 4.0, la preparación: el pulso y los acordes donde suenan, los toques del bajo y la batería, la puesta
al día de los temas viejos y la cola que no se cae porque se cortó internet."""
from __future__ import annotations

import json
import sys
import threading
import time
import types
from concurrent.futures import Future
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_v34 import Rig, once, until  # noqa: E402

SR = 44100
NOTE = {"C": 48, "G": 43, "Am": 45, "F": 41, "D": 50, "Em": 40}


@pytest.fixture(autouse=True)
def same_priority(monkeypatch):
    """Los hilos de la IA ceden ante todo lo demás: con la PC ocupada, estas pruebas no llegarían a tiempo."""
    import karaoke.pipeline as P

    monkeypatch.setattr(P, "low_priority", lambda: None)


def hz(midi: float) -> float:
    return 440 * 2 ** ((midi - 69) / 12)


def click(secs: float, at: list[float], freq: float, decay: float, amp: float = 0.5) -> np.ndarray:
    """Golpes con ataque seco (freq = 0: ruido)."""
    x, n = np.zeros(int(secs * SR), np.float32), int(decay * 6 * SR)
    t = np.arange(n) / SR
    body = np.diff(np.random.default_rng(3).normal(0, 0.3, n + 3), 3) if not freq else \
        np.sin(2 * np.pi * freq * t) * np.minimum(1, t / 0.003)
    hit = (amp * body * np.exp(-t / decay)).astype(np.float32)
    for a in at:
        i = int(a * SR)
        x[i:i + n] += hit[: max(0, len(x) - i)]
    return x


def tone(secs: float, notes: list[tuple[float, float, float]], amp: float = 0.2, over: int = 3) -> np.ndarray:
    """(desde, hasta, nota MIDI) con ataque y algunos armónicos."""
    x = np.zeros(int(secs * SR), np.float32)
    for a, b, m in notes:
        i, j = int(a * SR), min(len(x), int(b * SR))
        t = np.arange(j - i) / SR
        env = np.minimum(1, t / 0.004) * np.minimum(1, (b - a - t) / 0.01) * (0.5 + 0.5 * np.exp(-t * 4))
        x[i:j] += (amp * env * sum(np.sin(2 * np.pi * hz(m) * k * t) / k for k in range(1, over + 1))).astype(np.float32)
    return x


def save(folder: Path, **stems: np.ndarray) -> Path:
    (folder / "stems").mkdir(parents=True, exist_ok=True)
    for name, x in stems.items():
        sf.write(folder / "stems" / f"{name}.flac", np.stack([x, x], 1), SR, format="FLAC")
    return folder


def song(folder: Path, bpm: float = 104, names: str = "C G Am F", bars: int = 16, first: float = 0.7, cents: float = 0,
         drums: bool = True) -> tuple[Path, list[float]]:
    """Un tema de juguete: bombo en 1 y 3, redoblante en 2 y 4, hi-hat en corcheas, un acorde por compás."""
    beat = 60 / bpm
    beats = [first + beat * k for k in range(bars * 4)]
    secs = beats[-1] + 2 * beat
    prog = names.split()
    roots = [NOTE[prog[k % len(prog)]] + cents / 100 for k in range(bars)]
    third = [3 if prog[k % len(prog)].endswith("m") else 4 for k in range(bars)]
    at = [(first + 4 * beat * k, first + 4 * beat * (k + 1)) for k in range(bars)]
    d = click(secs, beats[::2], 60, 0.05, 0.7) + click(secs, beats[1::2], 900, 0.05, 0.5)
    d += click(secs, [b + e * beat / 2 for b in beats for e in (0, 1)], 0, 0.008, 0.15)
    d += np.random.default_rng(5).normal(0, 0.004, len(d)).astype(np.float32)  # el aire de la sala
    bass = tone(secs, [(a + i * beat, a + (i + 0.9) * beat, r - 12) for (a, _), r in zip(at, roots) for i in range(4)], 0.3)
    other = sum(tone(secs, [(a, b, r + k + 12) for (a, b), r, k in zip(at, roots, ks)], 0.12)
                for ks in ([0] * bars, third, [7] * bars))
    save(folder, drums=d if drums else d * 1e-4, bass=bass, other=other)
    return folder, beats


def off(got: list[float], want: list[float]) -> np.ndarray:
    """A cuánto quedó cada golpe de verdad del detectado más cercano, en ms."""
    g = np.array(got)
    return np.array([1000 * (g[np.abs(g - w).argmin()] - w) for w in want])


# ---------------------------------------------------------------- pulso, acordes y partes
@pytest.mark.parametrize("bpm", [96, 124])
def test_beats_fall_on_the_hit(tmp_path, bpm):
    from karaoke import acordes

    d, beats = song(tmp_path, bpm)
    data = acordes.analyze(d, "", "", online=False)
    assert data["version"] == acordes.VERSION and data["bpm"] == pytest.approx(bpm, rel=0.01)
    e = off(data["beats"], beats[2:-2])
    assert abs(np.median(e)) < 8 and np.percentile(np.abs(e), 90) < 15  # hasta la 3.7: 56 ms antes


def test_chords_change_on_their_beat_and_not_one_before(tmp_path):
    from karaoke import acordes

    d, beats = song(tmp_path, 110, "C Am F G")
    data = acordes.analyze(d, "", "", online=False)
    want = [(beats[4 * k], "C Am F G".split()[k % 4]) for k in range(1, 15)]
    for t, n in want:
        s = min(data["chords"], key=lambda s: abs(s["t"] - t))
        assert abs(s["t"] - t) < 0.03 and s["n"] == n, (t, n, data["chords"])


def test_a_song_without_drums_follows_the_band(tmp_path):
    from karaoke import acordes

    d, beats = song(tmp_path, 100, drums=False)
    data = acordes.analyze(d, "", "", online=False)
    assert data["bpm"] == pytest.approx(100, rel=0.01)
    assert np.percentile(np.abs(off(data["beats"], beats[2:-2])), 90) < 40


def test_tuning_in_cents(tmp_path):
    from karaoke import acordes

    got = {}
    for c in (0, 18, -31.8):  # -31,8 = La 432
        d, _ = song(tmp_path / str(c), 120, bars=6, cents=c)
        got[c] = acordes.analyze(d, "", "", online=False)["cents"]
    assert got[18] - got[0] == pytest.approx(18, abs=1.5) and got[-31.8] - got[0] == pytest.approx(-31.8, abs=1.5)
    assert abs(got[0]) < 2 and all(-50 <= c <= 50 and round(c, 1) == c for c in got.values())


def test_solo_and_intro_go_where_nobody_sings():
    from karaoke import acordes

    sec = lambda t: {"kind": "section", "text": t}  # noqa: E731
    row = lambda *n: {"kind": "chords", "text": " ".join(n), "chords": [{"n": x, "col": 0} for x in n]}  # noqa: E731
    say = lambda t: {"kind": "sung", "text": t, "chords": [{"n": "Am", "col": 0}]}  # noqa: E731
    sheet = {"lines": [sec("[Intro]"), row("C", "G"), sec("[Verse 1]"), say("hoy te vi pasar"), say("por la vereda"),
                       sec("[Solo]"), row("F", "G"), sec("[Verse 2]"), say("mañana vuelvo a verte"), say("si querés"),
                       sec("[Outro]"), row("C")]}
    lines = [{"start": 9.0, "end": 12.0, "text": "Hoy te vi pasar"}, {"start": 13.0, "end": 16.0, "text": "Por la vereda"},
             {"start": 41.0, "end": 44.0, "text": "Mañana vuelvo a verte"}, {"start": 45.0, "end": 47.5, "text": "Si querés"}]
    acordes._place_sheet(sheet, lines, [2.0 * k for k in range(40)], 70.0)
    at = {ln["text"]: ln["t"] for ln in sheet["lines"] if ln["kind"] == "section"}
    assert at["[Intro]"] < 2 and at["[Verse 1]"] == pytest.approx(8, abs=1.1)
    assert at["[Solo]"] == pytest.approx(16, abs=2.1)  # cuando termina de cantar, no pegado a la estrofa que sigue
    assert at["[Verse 2]"] == pytest.approx(40, abs=1.1) and 46 <= at["[Outro]"] <= 50
    t = [ln["t"] for ln in sheet["lines"]]
    assert t == sorted(t)


def test_again_needs_no_internet_and_keeps_the_sheet(tmp_path, monkeypatch):
    from karaoke import acordes

    monkeypatch.setattr(acordes, "find_sheet", lambda *a: pytest.fail("buscó en internet"))
    d, _ = song(tmp_path, 104, "C G Am F")
    old = acordes.analyze(d, "", "", online=False)
    names = "C G Am F".split()
    old.update(version=2, source="ultimate-guitar", sheet={"capo": 2, "shift": 3, "lines": [
        {"kind": "chords", "text": " ".join(names), "t": 1.0, "e": 2.0, "chords": [{"n": n, "col": 3 * i} for i, n in enumerate(names)]}] * 4})
    new = acordes.again(d, old, [])
    assert new["version"] == acordes.VERSION and new["source"] == "ultimate-guitar"
    assert new["sheet"]["capo"] == 2 and new["sheet"]["shift"] == 3  # ya estaba en el tono en que suena
    assert [c["n"] for c in new["sheet"]["lines"][0]["chords"]] == names


# ---------------------------------------------------------------- las correcciones del músico
def analysis(lag: float = 0.0, down: int = 0, names: str = "C G Am F", bpm: float = 120) -> dict:
    beat = 60 / bpm
    beats = [round(1 + lag + beat * k, 3) for k in range(64)]
    ns = names.split()
    segs = [{"t": round(1 + lag + 4 * beat * k, 2), "e": round(1 + lag + 4 * beat * (k + 1), 2), "n": ns[k % len(ns)]}
            for k in range(16)]
    return {"version": 2, "bpm": bpm, "beats": beats, "downbeat": down, "chords": segs, "key": "C", "sheet": None}


def test_corrections_follow_their_chord():
    from karaoke import acordes
    from karaoke.correcciones import apply_edits

    old, new = analysis(-0.5), analysis(0.056)  # los acordes viejos caían un pulso antes
    ed = {"at": [{"t": old["chords"][5]["t"], "n": "G7"}, {"t": old["chords"][6]["t"], "n": "D"}], "all": {"F": "Dm"}}
    out = acordes.move_edits(ed, old, new)
    got = [s["n"] for s in apply_edits(new, out)["chords"]]
    assert got[5] == "G7" and got[6] == "D" and got.count("G7") == got.count("D") == 1
    assert out["all"] == {"F": "Dm"} and out["at"][0]["t"] == new["chords"][5]["t"]


def test_a_corrected_chord_that_vanished_is_put_back():
    from karaoke import acordes
    from karaoke.correcciones import apply_edits

    old, new = analysis(), analysis(0.056)
    new["chords"][5:7] = [{"t": new["chords"][5]["t"], "e": new["chords"][6]["e"], "n": "Am"}]  # ya no ve el Sol
    out = acordes.move_edits({"at": [{"t": old["chords"][5]["t"], "n": "Gsus4"}]}, old, new)
    fixed = apply_edits(new, out)["chords"]
    assert [s["n"] for s in fixed][4:8] == ["C", "Gsus4", "Am", "F"]
    assert all(a["e"] == b["t"] for a, b in zip(fixed, fixed[1:]))


@pytest.mark.parametrize("ed", [{"shift": 2}, {"meter": 3, "shift": 1}, {"pulse": 0.5, "shift": 1}, {"pulse": 2}])
def test_the_one_stays_where_the_musician_put_it(ed):
    from karaoke import acordes
    from karaoke.correcciones import apply_edits

    old, new = analysis(), analysis(0.056, down=3)
    ones = lambda d: d["beats"][d["downbeat"]::d.get("meter", 4)]  # noqa: E731
    a, b = ones(apply_edits(old, ed)), ones(apply_edits(new, acordes.move_edits(ed, old, new)))
    assert np.abs(off(b, a[1:-1]) - 56).max() < 5


def test_corrections_survive_the_real_tempo_and_empty_analyses():
    from karaoke import acordes
    from karaoke.correcciones import apply_edits

    old, new = analysis(bpm=60), analysis(0.05, bpm=120)  # el pulso viejo era la mitad y el músico lo había puesto al doble
    out = acordes.move_edits({"pulse": 2}, old, new)
    assert apply_edits(new, out)["bpm"] == 120
    assert acordes.move_edits({"shift": 1}, {"beats": []}, new) == {"shift": 1}


def test_saved_loops_stay_on_the_beat():
    from karaoke import acordes

    old, new = analysis(), analysis(0.056)
    out = acordes.move_loops([{"n": "solo", "a": 3.0, "b": 7.0}, {"n": "a mano", "a": 3.21, "b": 6.8}], old, new)
    assert out == [{"n": "solo", "a": 3.06, "b": 7.06}, {"n": "a mano", "a": 3.21, "b": 6.8}]


# ---------------------------------------------------------------- toques.json
def test_hits_and_bass_notes(tmp_path):
    from karaoke import toques

    d, beats = song(tmp_path, 104, bars=8)
    out = toques.analyze(d / "stems")
    assert set(out) == {"version", "bass", "drums"} and set(out["drums"]) == {"kick", "snare", "hat"}
    assert np.abs(off(out["drums"]["kick"], beats[::2])).max() < 12
    assert np.abs(off(out["drums"]["snare"], beats[1::2])).max() < 12
    assert 32 <= len(out["bass"]) <= 35  # cuatro negras por compás: las repetidas no se pegan
    assert all(b - a >= 0.06 and round(a, 3) == a and isinstance(m, int) for a, b, m in out["bass"])
    play = [min(out["bass"], key=lambda n: abs(n[0] - b))[2] for b in beats[:32]]
    assert play == [m for m in (36, 31, 33, 29) * 2 for _ in range(4)]
    assert np.abs(off([a for a, _, _ in out["bass"]], beats[:32])).max() < 35


def test_silent_instruments_are_skipped(tmp_path):
    from karaoke import toques

    d, _ = song(tmp_path, bars=4, drums=False)
    (d / "stems" / "bass.flac").unlink()
    assert toques.analyze(d / "stems") == {"version": 1, "bass": [], "drums": {"kick": [], "snare": [], "hat": []}}


def test_a_dropped_frame_does_not_split_a_note(monkeypatch):
    from karaoke import daw
    from karaoke.ia import notas

    midi = np.full(170, 40.0)
    midi[[30, 60]] = midi[100:] = np.nan  # dos cuadros perdidos: en el primero la nota sigue; en el segundo la vuelven a tocar
    monkeypatch.setattr(notas, "track", lambda *a, **k: (midi, np.ones(170)))
    monkeypatch.setattr(notas, "smooth", lambda m, loud: np.where(np.isfinite(m) & loud, m * 10, 0))
    env = np.repeat([0.3] * 30 + [0.26] * 31 + [0.45] * 39 + [0.01] * 70, 320)
    y = (env * np.sin(np.arange(len(env)) / 16000 * 2 * np.pi * 100)).astype(np.float32)
    monkeypatch.setattr(daw.sonido, "mono16k", lambda x: y)
    got = [(round(a, 2), round(b, 2)) for a, b, _, _ in daw.bass_notes(np.zeros((2, 10)))]
    assert got == [(0.0, 1.2), (1.22, 2.0)]


# ---------------------------------------------------------------- poner al día los temas viejos
def ready(r: Rig, sid: int, **files) -> Path:
    """Un tema ya terminado, con archivos de mentira."""
    d = r.s.song_dir(sid)
    (d / "stems").mkdir(parents=True, exist_ok=True)
    for n in ("vocals", "drums", "bass", "other"):
        (d / "stems" / f"{n}.flac").write_bytes(b"x")
    (d / "lyrics.json").write_text('{"lines": [{"start": 1, "end": 2, "text": "a"}]}', encoding="utf-8")
    for name, data in files.items():
        (d / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
    r.db.update_song(sid, status="ready", done=1, stage="Lista", progress=1.0, artist="A", track="T", chords="web")
    return d


def stub_analysis(monkeypatch, lag: float = 0.056):
    from karaoke import acordes, toques

    new = {**analysis(lag), "version": acordes.VERSION, "cents": 3.0}
    seen = []
    monkeypatch.setattr(acordes, "again", lambda d, old, lines: seen.append((d.name, len(lines))) or json.loads(json.dumps(new)))
    monkeypatch.setattr(acordes, "analyze", lambda *a, **k: pytest.fail("no hace falta internet"))
    monkeypatch.setattr(toques, "analyze", lambda stems: {"version": toques.VERSION, "bass": [], "drums": {}})
    return new, seen


def test_old_songs_are_brought_up_to_date_quietly(tmp_path, monkeypatch):
    import karaoke.pipeline as P

    monkeypatch.setattr(P, "SETTLE", -1)
    new, seen = stub_analysis(monkeypatch)
    r = Rig(tmp_path, 2)
    a, b = r.ids
    old = analysis()
    d = ready(r, a, acordes=old, mis_acordes={"at": [{"t": old["chords"][5]["t"], "n": "G7"}]})
    e = ready(r, b, acordes={**new, "marca": 1}, toques={"version": 1, "bass": [], "drums": {}})
    r.db.update_song(a, options={"loops": [{"n": "solo", "a": 3.0, "b": 7.0}], "notes": "x"})
    before = (e / "acordes.json").read_bytes()
    r.pl.start()
    assert until(lambda: not r.pl._chores and (d / "toques.json").exists())
    time.sleep(0.2)
    data = json.loads((d / "acordes.json").read_text(encoding="utf-8"))
    ed = json.loads((d / "mis_acordes.json").read_text(encoding="utf-8"))
    assert data["version"] == new["version"] and data["cents"] == 3.0 and len(seen) == 1
    assert ed["at"] == [{"t": new["chords"][5]["t"], "n": "G7"}]
    s = r.db.get_song(a)
    assert s["options"] == {"loops": [{"n": "solo", "a": 3.06, "b": 7.06}], "notes": "x"} and s["song_key"] == "C"
    assert (e / "acordes.json").read_bytes() == before  # el que ya estaba al día no se toca
    # nunca figura como que se está preparando
    songs = [n["song"] for n in r.notes if n["type"] == "song"]
    assert songs and all((x["status"], x["stage"], x["done"]) == ("ready", "Lista", 1) for x in songs)
    assert all(n["current"] is None and not n["order"] for n in r.notes if n["type"] == "proc")


def test_nothing_is_touched_while_someone_is_on_stage(tmp_path, monkeypatch):
    import karaoke.pipeline as P
    from karaoke import acordes

    monkeypatch.setattr(P, "SETTLE", -1)
    new, _ = stub_analysis(monkeypatch)
    r = Rig(tmp_path, 1)
    (a,) = r.ids
    d = ready(r, a, acordes=analysis())
    on = [True]
    r.pl.singing = lambda: on[0]
    r.pl._chores = [a]
    assert r.pl._busy()  # con alguien cantando ni empieza
    was = (d / "acordes.json").read_bytes()
    r.pl._chore(r.pl._chores.pop())  # y si subió mientras se analizaba, no se guarda y queda para después
    assert (d / "acordes.json").read_bytes() == was and not (d / "toques.json").exists() and r.pl._chores == [a]
    on[0] = False
    assert not r.pl._busy()
    r.pl.hold_all = True  # pausaron todo para usar la PC en otra cosa
    assert r.pl._busy()
    r.pl._chore(r.pl._chores.pop())
    assert json.loads((d / "acordes.json").read_text(encoding="utf-8"))["version"] == acordes.VERSION
    assert (d / "toques.json").exists() and r.pl._chores == []


def test_a_failed_refresh_leaves_the_song_alone(tmp_path, monkeypatch):
    from karaoke import acordes

    stub_analysis(monkeypatch)
    monkeypatch.setattr(acordes, "again", lambda *a: 1 / 0)
    r = Rig(tmp_path, 1)
    d = ready(r, r.ids[0], acordes=analysis())
    was = (d / "acordes.json").read_bytes()
    r.pl._chore(r.ids[0])
    assert (d / "acordes.json").read_bytes() == was and r.db.get_song(r.ids[0])["chords"] == "web"


def test_a_bad_link_does_not_take_the_chords_away(tmp_path, monkeypatch):
    from karaoke import acordes

    r = Rig(tmp_path, 2)
    a, b = r.ids
    r.pl._chords = type(r.pl)._chords.__get__(r.pl)
    monkeypatch.setattr(acordes, "sheet_from_url", lambda url: None)
    ready(r, a, acordes=analysis())
    ready(r, b)
    for sid in (a, b):
        r.pl._chords(sid, "https://lacuerda.net/x")
        assert "No se pudo leer ese cifrado" in r.notes[-1]["text"]
    assert [r.db.get_song(x)["chords"] for x in (a, b)] == ["web", "none"]


def test_messages_do_not_carry_folders(tmp_path):
    """Los errores de un tema los ven también los celulares, y las carpetas llevan el nombre del usuario."""
    from karaoke import sonido
    from karaoke.pipeline import _friendly

    f = tmp_path / "Ana Pérez" / ("carpeta " * 8 + "larga") / "audio.m4a"  # tan larga que el mensaje se corta en el medio
    f.parent.mkdir(parents=True)
    f.write_bytes(b"esto no es audio" * 50)
    with pytest.raises(RuntimeError) as e:
        sonido.decode(f)
    said = _friendly(e.value)
    assert said.startswith("No se pudo leer el audio") and "Pérez" not in said and "carpeta" not in said and tmp_path.name not in said
    assert "audio.m4a" in said
    for text, out in {r"No abre C:\Casa\Ana P\x\a.wav: roto": "No abre a.wav: roto", "'C:\\\\Casa\\\\Ana\\\\a.wav'": "'a.wav'",
                      "No abre /home/ana/.local/a.wav: roto": "No abre a.wav: roto", "D:/x/y/a.wav": "a.wav",
                      "Mirá https://youtu.be/a/b/c y/o esto": "Mirá https://youtu.be/a/b/c y/o esto"}.items():
        assert _friendly(RuntimeError(text)) == out


def test_long_messages_lose_the_folders_before_being_cut():
    """En Mac y Linux, media ruta (sin la barra del principio) ya no parece una ruta y se veía el nombre."""
    from karaoke.config import last_words, no_folders

    said = ("Error opening input file /Volumes/disco/ana/" + "carpeta/" * 12 + "ana/audio.m4a.\n"
            "Error opening input files: Invalid data found when processing input\n")
    assert "ana/" in no_folders(said[-160:])  # cortar primero la dejaba
    for err in (said, said.encode()):
        assert last_words(err, 160) == ("Error opening input file audio.m4a.\n"
                                        "Error opening input files: Invalid data found when processing input")


def test_leftover_variants_are_dropped_and_nothing_else(tmp_path, monkeypatch):
    stub_analysis(monkeypatch)
    r = Rig(tmp_path, 1)
    d = ready(r, r.ids[0])
    for n in ("v_k+2_t100", "v_k+0_t90.abcd1234", "otra"):
        (d / "stems" / n).mkdir()
        (d / "stems" / n / "bass.flac").write_bytes(b"x")
    r.pl._mixing.acquire()  # se está exportando: sus pistas de paso están ahí
    r.pl._chore(r.ids[0])
    assert (d / "stems" / "v_k+2_t100").exists()
    r.pl._mixing.release()
    r.pl._chore(r.ids[0])
    assert sorted(p.name for p in (d / "stems").iterdir()) == ["bass.flac", "drums.flac", "other.flac", "otra", "vocals.flac"]


def test_new_songs_get_their_hits_and_new_chords_move_the_corrections(tmp_path, monkeypatch):
    from karaoke import acordes, toques

    new = {**analysis(0.056), "version": acordes.VERSION}
    monkeypatch.setattr(acordes, "analyze", lambda *a, **k: json.loads(json.dumps(new)))
    monkeypatch.setattr(toques, "analyze", lambda stems: {"version": 1, "bass": [[1, 2, 40]], "drums": {}})
    r = Rig(tmp_path, 1)
    sid = r.ids[0]
    d = ready(r, sid, acordes=analysis(), mis_acordes={"shift": 1})
    assert r.pl._chords(sid)["bpm"] == 120
    assert json.loads((d / "toques.json").read_text())["bass"] == [[1, 2, 40]]
    assert json.loads((d / "mis_acordes.json").read_text()) == {"shift": 1}
    r.pl.save_chord_edits(sid, {"meter": 3})
    assert json.loads((d / "mis_acordes.json").read_text()) == {"meter": 3}


# ---------------------------------------------------------------- mezcla a un archivo
def test_export_mix_makes_only_what_sounds_and_cleans_up(tmp_path, monkeypatch):
    from karaoke import mezcla, variants

    r = Rig(tmp_path, 1)
    sid = r.ids[0]
    d = ready(r, sid)
    calls = []

    def variant(stems, key, tempo, progress=None, cents=0, only=None):
        calls.append((key, tempo, cents, sorted(only)))
        if not (key or cents or tempo != 1):
            return "stems"
        (stems / "v_k+2_t87.x").mkdir()
        return "stems/v_k+2_t87.x"

    def export(folder, root, artist, track, mix, key, tempo, fmt="mp3", cents=0):
        calls.append((folder.name, folder.exists(), key, tempo, fmt, cents))
        if fmt == "mal":
            raise RuntimeError("ffmpeg no pudo")
        return root / "a.mp3"

    monkeypatch.setattr(variants, "make_variant", variant)
    monkeypatch.setattr(mezcla, "export", export)
    monkeypatch.setattr(r.pl, "out_root", lambda kind: tmp_path)
    mix = {"guide": 0, "drums": 1, "bass": 0, "other": 1}
    assert r.pl.export_mix(sid, mix, 2, 0.87, "wav", cents=-12) == tmp_path / "a.mp3"
    assert calls == [(2, 0.87, -12, ["drums", "other"]), ("v_k+2_t87.x", True, 2, 0.87, "wav", -12)]
    with pytest.raises(RuntimeError, match="ffmpeg"):
        r.pl.export_mix(sid, mix, 2, 0.87, "mal")
    assert not list((d / "stems").glob("v_k*"))
    r.pl.export_mix(sid, mix, 0, 1.0)
    assert calls[-1][:2] == ("stems", True) and len(list((d / "stems").glob("*.flac"))) == 4  # las del tema, intactas
    with pytest.raises(RuntimeError, match="silencio"):
        r.pl.export_mix(sid, dict.fromkeys(("guide", "drums", "bass", "other", "backing"), 0), 0, 1.0)


# ---------------------------------------------------------------- la cola no se cae por algo de afuera
NO_NET = "<urlopen error [Errno 11001] getaddrinfo failed>"


def fail(msg):
    def fn(_sid):
        raise msg if isinstance(msg, Exception) else RuntimeError(msg)
    return fn


def test_without_internet_the_queue_waits_and_goes_on(tmp_path, monkeypatch):
    import karaoke.pipeline as P

    net = [False]
    monkeypatch.setattr(P, "_online", lambda: net[0])
    real = P._outside
    monkeypatch.setattr(P, "_outside", lambda e: (o := real(e)) and (o[0], 0.05, o[2]))
    r = Rig(tmp_path, 3)
    a, b, c = r.ids
    (r.s.song_dir(c)).mkdir(parents=True)
    (r.s.song_dir(c) / "audio.m4a").write_bytes(b"x")  # el 3 ya estaba bajado
    for sid in (a, b):
        r.behave[(sid, "fetch")] = lambda sid: None if net[0] else fail(NO_NET)(sid)
    monkeypatch.setattr(P.time, "time", time.time)
    r.pl.start()
    assert until(lambda: r.log.count((a, "fetch")) + r.log.count((b, "fetch")) > 1 and r.done(c))
    s = r.db.get_song(a)
    assert s["status"] == "queued" and s["error"] == "" and not r.pl._tries and "Sin internet" in s["stage"]
    net[0] = True
    r.pl._not_before.clear()
    r.pl._wake.set()
    assert until(lambda: r.done(a) and r.done(b), 30)


def test_outages_do_not_use_up_attempts(tmp_path, monkeypatch):
    import karaoke.pipeline as P
    from karaoke.gpu import NoRoom

    net = [False]
    monkeypatch.setattr(P, "_online", lambda: net[0])
    r = Rig(tmp_path, 2)
    a, b = r.pl.order = list(r.ids)
    for _ in range(6):
        r.pl._guarded("fetch", a, fail(NO_NET), a)
    assert r.db.get_song(a)["status"] == "queued" and a in r.pl.order and not r.pl._tries
    assert r.pl._next_song()[0] is None  # al 2 también le falta bajar: espera
    r.pl.control("resume", b)  # lo pidieron: se prueba ya
    assert r.pl._next_song()[0] == b
    r.pl._until.clear()
    r.pl._guarded("voice", a, fail(NoRoom("la placa no tiene 2 GB libres")), a)
    assert "placa" in r.db.get_song(a)["stage"] and r.pl._next_song()[0] is None and not r.pl._tries
    small = NoRoom("la placa no tiene 9 GB libres")
    small.never = True  # ni vacía le alcanza: esto sí se avisa
    r.pl._guarded("voice", a, fail(small), a)
    assert r.pl._tries == {str(a): 1}
    net[0] = True  # con internet andando, el problema es de ese tema
    r.pl._guarded("fetch", a, fail(NO_NET), a)
    assert r.pl._tries == {str(a): 2}
    assert P._outside(RuntimeError("Sign in to confirm you’re not a bot"))[1] == 300
    assert P._outside(RuntimeError("Sign in to confirm your age")) is None


def test_the_preparation_thread_survives_anything(tmp_path, monkeypatch):
    import karaoke.pipeline as P

    monkeypatch.setattr(P.time, "sleep", lambda s, real=time.sleep: real(min(s, 0.05)))
    r = Rig(tmp_path, 2)
    a, b = r.ids
    real, bad = r.db.update_song, [True]

    def update(sid, **f):
        if bad[0] and f.get("status") == "error":
            bad[0] = False
            raise OSError(28, "database or disk is full")
        real(sid, **f)

    monkeypatch.setattr(r.db, "update_song", update)
    r.behave[(a, "fetch")] = fail(P.DiskFull())
    r.pl.start()
    assert until(lambda: r.done(b))
    assert not bad[0] and any(n["type"] == "song" and n["song"]["status"] == "error" for n in r.notes)  # la pantalla se enteró

    monkeypatch.setattr(r.pl, "_prepare", fail("cualquier cosa"))
    r.db.update_song(b, status="queued", done=0)
    r.pl.enqueue(b)
    time.sleep(0.2)
    assert r.pl._thread.is_alive() and r.pl.current is None


def test_cuda_check_does_not_load_torch(monkeypatch):
    import karaoke.pipeline as P

    monkeypatch.setitem(sys.modules, "torch", None)
    assert P._cuda_broken(RuntimeError("CUDA error: algo")) is False


def test_a_singable_song_stays_singable_without_its_instruments(tmp_path, monkeypatch):
    import karaoke.pipeline as P

    monkeypatch.setattr(P, "WAIT", [0.01, 0.01, 0.01])
    r = Rig(tmp_path, 1)
    (a,) = r.ids

    def voice(sid):
        d = r.s.song_dir(sid)
        (d / "stems").mkdir(parents=True, exist_ok=True)
        for n in ("vocals", "instrumental"):
            (d / "stems" / f"{n}.flac").write_bytes(b"x")
        (d / "lyrics.json").write_text('{"lines": []}')
        r.db.update_song(sid, status="ready", done=0)

    r.behave[(a, "voice")] = voice
    r.behave[(a, "refine")] = fail("no hay memoria")
    r.pl.start()
    assert until(lambda: r.log.count((a, "refine")) == P.TRIES and r.idle())
    s = r.db.get_song(a)
    assert s["status"] == "ready" and s["done"] == 0 and not s["error"]  # done=0: se prueba de nuevo al abrir la app
    assert all(n["song"]["status"] == "ready" for n in r.notes if n["type"] == "song" and "instrumentos" in n["song"]["stage"])


# ---------------------------------------------------------------- pedidos sueltos
def test_backing_for_everyone_waits_for_the_new_songs(tmp_path):
    r = Rig(tmp_path, 4)
    a, b, c, new = r.ids
    did = []
    r.pl.backing = lambda sid: did.append(sid)
    r.pl.redo_lyrics = lambda sid, **kw: did.append(("letra", sid))
    r.pl.order = [new]
    r.pl.hold_all = True
    for _ in range(2):  # apretaron dos veces
        for sid in (a, b, c):
            r.pl.enqueue(sid, "backing")
    r.pl.enqueue(b, "lyrics", text="uno")
    r.pl.enqueue(b, "lyrics", text="dos")  # este es otro pedido
    assert [(j["job"], j["song_id"]) for j in r.pl.state()["jobs"]] == [
        ("lyrics", b), ("lyrics", b), ("backing", a), ("backing", b), ("backing", c)]
    r.pl.control("drop_jobs", c)
    r.pl._started = True
    threading.Thread(target=r.pl._run, daemon=True).start()
    assert until(lambda: len(did) == 2)
    time.sleep(0.2)
    assert did == [("letra", b)] * 2  # en pausa solo sale lo que se pidió para un tema
    r.behave[(new, "voice")] = lambda sid: did.append("nuevo")
    r.pl.control("resume_all")
    assert until(lambda: len(did) == 5)
    assert did[2:] == ["nuevo", a, b] and until(lambda: r.pl.state()["jobs"] == [])


def test_backing_is_not_separated_twice(tmp_path, monkeypatch):
    from karaoke import separate

    r = Rig(tmp_path, 1)
    d = ready(r, r.ids[0])
    for n in ("lead", "backing"):
        (d / "stems" / f"{n}.flac").write_bytes(b"x")
    monkeypatch.setattr(separate, "separate_backing", lambda *a: pytest.fail("ya estaba"))
    r.pl.backing(r.ids[0])


def test_paused_queue_releases_the_card(tmp_path, monkeypatch):
    import karaoke.pipeline as P

    monkeypatch.setattr(P, "IDLE", -1)
    r = Rig(tmp_path, 1)
    freed = threading.Event()
    r.pl.unload_models = freed.set
    r.pl._models_loaded = True
    r.pl.order, r.pl.hold_all = list(r.ids), True
    r.pl._wake.set()
    r.pl._turn()
    assert freed.is_set()


def test_preload_only_what_is_on_disk_and_once(tmp_path, monkeypatch):
    import karaoke.pipeline as P
    from karaoke import separate
    from karaoke.config import Settings
    from karaoke.db import DB
    from karaoke.gpu import gpu
    from karaoke.ia import pesos

    s = Settings(data_dir=tmp_path / "lib", models_dir=tmp_path / "m")
    s.ensure_dirs()
    pl = P.Pipeline(s, DB(s.db_path))
    s.ai_voice = "voz_agil"
    got = []
    monkeypatch.setattr(gpu, "ensure", lambda *a, **k: True)
    monkeypatch.setattr(pesos, "ready", lambda d, name: name != "voz_agil")
    monkeypatch.setattr(separate, "load", lambda st, name, say=None: got.append(name))
    pl._warm()
    assert got == ["letra"]  # el elegido recién no está: lo baja el tema, mostrando cuánto falta
    gate, runs = threading.Event(), []
    pl._warm = lambda: (runs.append(1), gate.wait(5))
    pl._started = True
    for _ in range(5):
        pl.warm()
    assert until(lambda: runs) and pl._warming
    gate.set()
    assert until(lambda: not pl._warming) and runs == [1]


# ---------------------------------------------------------------- video de fondo
def test_own_video_goes_in_the_background(tmp_path, monkeypatch):
    import karaoke.pipeline as P
    from karaoke import localfile

    r = Rig(tmp_path, 1)
    (a,) = r.ids
    r.db.update_song(a, options={})
    d = r.s.song_dir(a)
    d.mkdir(parents=True)
    (d / "source.mov").write_bytes(b"hevc")
    s = {**r.db.get_song(a), "url": "file:La Banda - Tema.mov"}
    gate = threading.Event()
    r.pl._find_lyrics = r.pl._find_sheet = lambda *a: None
    r.pl._get_genre = lambda *a: None

    def imp(src, dest, name, title, artist, video=True):
        assert video is False
        (dest / "audio.m4a").write_bytes(b"x")
        return {"title": "T", "artist": "A", "track": "T", "duration": 60, "has_cover": True, "wants_video": True}

    def later(src, dest, wanted):
        assert wanted()
        gate.wait(5)
        (dest / "video.mp4").write_bytes(b"x")
        return dest / "video.mp4"

    monkeypatch.setattr(localfile, "import_file", imp)
    monkeypatch.setattr(localfile, "import_video", later)
    r.pl._import(a, s, d)  # vuelve enseguida: el tema sigue con la voz
    assert (d / "source.mov").exists() and (d / "meta.json").exists() and P.audio_file(d)
    r.pl._bring_video(a, s, d)  # ya se está haciendo: no arranca otro
    gate.set()
    assert until(lambda: (d / "video.mp4").exists() and not (d / "source.mov").exists() and not r.pl._videos)


def test_missing_videos_are_tried_three_times(tmp_path, monkeypatch):
    import karaoke.pipeline as P

    net, asked = [True], []
    monkeypatch.setattr(P, "_online", lambda: net[0])
    stub_analysis(monkeypatch)
    r = Rig(tmp_path, 1)
    (a,) = r.ids
    d = ready(r, a, meta={"wants_video": True, "title": "x"})

    def down(url, dest, h):
        asked.append(url)
        raise RuntimeError("HTTP Error 403: Forbidden" if net[0] else NO_NET)

    monkeypatch.setattr(P.youtube, "download_video", down)
    net[0] = False
    r.pl._chore(a)  # sin internet no se cuenta
    assert until(lambda: len(asked) == 1 and not r.pl._videos)
    net[0] = True
    for k in range(5):
        r.pl._chore(a)
        assert until(lambda: not r.pl._videos)
    assert len(asked) == 4 and json.loads((d / "meta.json").read_text()) == {"wants_video": True, "title": "x", "video_tries": 3}


# ---------------------------------------------------------------- letra
def lyric_rig(tmp_path, monkeypatch):
    from karaoke import align, ctc

    r = Rig(tmp_path, 1)
    heard = [{"w": w, "start": 1.0 + i, "end": 1.5 + i, "p": 1} for i, w in enumerate("la la oh la".split())]
    monkeypatch.setattr(align, "transcribe", lambda *a: (heard, "es"))
    monkeypatch.setattr(ctc, "emissions", fail("sin placa"))
    r.pl._warm_whisper = lambda: None
    return r


def test_lyrics_down_is_not_no_lyrics(tmp_path, monkeypatch):
    from karaoke import lyrics as L

    r = lyric_rig(tmp_path, monkeypatch)
    (a,) = r.ids
    d = ready(r, a)
    (d / "lyrics.json").unlink()
    state = ["caído"]

    def search(*args):
        if state[0] == "caído":
            raise L.LyricsDown("nadie contestó")
        return state[0]

    monkeypatch.setattr(L, "search_lrclib", search)
    voice = np.zeros(16000 * 10, np.float32)
    data = r.pl.make_lyrics(a, voice16=voice)  # preparándose: sale con la de la IA y queda anotado
    assert data["source"] == "whisper" and data["lrclib_down"] is True
    was = (d / "lyrics.json").read_bytes()
    monkeypatch.setattr(r.pl, "_say", lambda *a: lambda p, m: None)
    r.pl.redo_lyrics(a, voice16=voice)  # pedida a mano: queda la que había
    assert (d / "lyrics.json").read_bytes() == was
    assert "quedó la que había" in r.notes[-1]["text"] and r.db.get_song(a)["status"] == "ready"
    r.pl._ask_lyrics_again(a, r.db.get_song(a), d)
    assert r.pl.state()["jobs"] == [] and (d / "lyrics.json").read_bytes() == was
    state[0] = {"id": 7}
    r.pl._ask_lyrics_again(a, r.db.get_song(a), d)  # volvió internet y la tenía
    assert [j["job"] for j in r.pl.state()["jobs"]] == ["lyrics"]
    state[0] = None
    r.pl._ask_lyrics_again(a, r.db.get_song(a), d)  # contestó que no la tiene: no se pregunta más
    left = json.loads((d / "lyrics.json").read_text(encoding="utf-8"))
    assert "lrclib_down" not in left and left["lines"] == json.loads(was)["lines"]


def test_edited_lyrics_are_not_replaced(tmp_path, monkeypatch):
    from karaoke import lyrics as L

    monkeypatch.setattr(L, "search_lrclib", lambda *a: pytest.fail("la corrigieron a mano"))
    r = Rig(tmp_path, 1)
    d = ready(r, r.ids[0], lyrics={"source": "whisper", "lrclib_down": True, "edited": 5, "lines": []})
    r.pl._ask_lyrics_again(r.ids[0], r.db.get_song(r.ids[0]), d)


def test_lyrics_edited_while_the_new_ones_come_stay(tmp_path, monkeypatch):
    """La app sale sola a buscar la letra que faltaba: si mientras tanto la corrigen a mano, gana la mano."""
    from karaoke import lyrics as L

    r = lyric_rig(tmp_path, monkeypatch)
    (a,) = r.ids
    by_ear = {"source": "whisper", "lrclib_down": True, "lines": [{"text": "la", "start": 1, "end": 2}]}
    mine = {**by_ear, "edited": 5}
    d = ready(r, a, lyrics=by_ear)
    r.db.update_song(a, lyrics_offset=0.4)
    monkeypatch.setattr(r.pl, "_say", lambda *x: lambda p, m: None)
    monkeypatch.setattr(L, "search_lrclib", lambda *x: {"id": 7, "plainLyrics": "la la oh la"})
    save = lambda data: (d / "lyrics.json").write_text(json.dumps(data), encoding="utf-8")  # noqa: E731
    now = lambda: json.loads((d / "lyrics.json").read_text(encoding="utf-8"))  # noqa: E731
    voice = np.zeros(16000 * 10, np.float32)
    r.pl._ask_lyrics_again(a, r.db.get_song(a), d)
    *_, kw = r.pl.q.get_nowait()
    save(mine)  # 1) mientras el pedido esperaba su turno
    r.pl.redo_lyrics(a, voice16=voice, **kw)
    assert now() == mine
    save(by_ear)
    search = r.pl._found
    r.pl._found = lambda *x: save(mine) and search(*x)  # 2) mientras se acomodaba a la voz
    r.pl.redo_lyrics(a, voice16=voice, **kw)
    assert now() == mine and r.db.get_song(a)["lyrics_offset"] == 0.4 and r.db.get_song(a)["status"] == "ready"
    assert not [n for n in r.notes if n["type"] == "notice"]
    r.pl._found = search
    save(by_ear)  # 3) nadie la tocó
    r.pl.redo_lyrics(a, voice16=voice, **kw)
    assert now()["lrclib_id"] == 7 and r.db.get_song(a)["lyrics_offset"] == 0
    save(mine)
    r.pl.redo_lyrics(a, voice16=voice)  # pedida a mano: siempre
    assert now()["lrclib_id"] == 7


def test_draft_does_not_search_again_what_is_settled(tmp_path, monkeypatch):
    from karaoke import ctc, pipeline as P
    from karaoke.ia import notas

    lines = [{"text": f"linea numero {k}", "start": 2.0 + 4 * k} for k in range(20)]
    asked = []

    def align(v16, texts, models, dev, partial=False, em=None):
        """Cada palabra dura 0,8 s y cada línea empieza a los 2 + 4k: em trae en qué segundo del tema está cada cuadro."""
        t0 = float(em[0, 0])
        asked.append((texts[0], len(texts), round(t0, 2)))
        first = int(texts[0].split()[-1])
        out = []
        for k in range(first, first + len(texts)):
            ws = []
            for j, w in enumerate(f"linea numero {k}".split()):
                a = 2.0 + 4 * k + j
                ws.append({"w": w, "start": round(a - t0, 3), "end": round(a + 0.8 - t0, 3), "conf": -0.1}
                          if a + 0.8 < len(v16) / 16000 else {"w": w})
            out.append(ws)
        return out

    def emissions(x, *a):
        n = len(x) // 320
        return np.repeat((np.arange(n) * 0.02 + state["from"])[:, None], 3, 1)

    state = {"from": 0.0}
    monkeypatch.setattr(ctc, "align_words", align)
    monkeypatch.setattr(ctc, "emissions", emissions)
    monkeypatch.setattr(notas, "reference", lambda x: {"midi": [0] * (len(x) // 320)})
    r = Rig(tmp_path, 1)
    sid = r.ids[0]
    r.s.song_dir(sid).mkdir(parents=True)
    fut: Future = Future()
    fut.set_result({"id": 1})
    r.pl._lyrics[sid] = fut
    dr = P._Draft(r.pl, sid, {"artist": "", "track": ""}, 90.0)
    dr.lines, dr.synced = lines, True
    voice = np.zeros((2, 90 * SR), np.float32)
    for at in (30, 46, 62):
        state["from"] = max(0.0, (len(dr.v16) - 2 * 16000) // 320 * 0.02)
        assert dr.extend(voice, at * SR)
    assert asked[0] == ("linea numero 0", 20, 0.0)
    assert asked[1][0] == "linea numero 4" and asked[1][2] == pytest.approx(16.8, abs=0.03)  # las dos últimas se repasan
    assert asked[2][0] == "linea numero 8"
    out = json.loads((r.s.song_dir(sid) / "lyrics.json").read_text(encoding="utf-8"))["lines"]
    assert [round(x["start"], 1) for x in out] == [2.0 + 4 * k for k in range(20)]
    broken: Future = Future()
    broken.set_exception(RuntimeError("sin internet"))
    r.pl._lyrics[sid] = broken
    assert dr.extend(voice, 70 * SR) is False


# ---------------------------------------------------------------- Whisper y la placa
@pytest.fixture
def whisper(monkeypatch):
    from karaoke import align, config

    made = []

    class Model:
        def __init__(self, name, device, compute_type):
            made.append(device)

    fake = types.ModuleType("faster_whisper")
    fake.WhisperModel = Model
    monkeypatch.setitem(sys.modules, "faster_whisper", fake)
    monkeypatch.setattr(config, "cuda_available", lambda: True)
    monkeypatch.setattr(config, "prepare_cuda_dlls", lambda: None)
    align.unload_whisper()
    align._fell_back = False
    yield align, made
    align.unload_whisper()
    align._fell_back = False


def test_whisper_goes_back_to_the_card(whisper, monkeypatch):
    from karaoke.gpu import NoRoom, gpu

    align, made = whisper
    room = [False]

    def ensure(name, wait=120, say=None):
        if not room[0] and wait:
            raise NoRoom("ocupada")
        return room[0]

    monkeypatch.setattr(gpu, "ensure", ensure)
    align.load_whisper("m")
    align.load_whisper("m")
    assert made == ["cpu"] and align.whisper_loaded() and not align.whisper_on_gpu()  # no ocupa lugar en la placa
    room[0] = True
    align.load_whisper("m")
    align.load_whisper("m")
    assert made == ["cpu", "cuda"] and align.whisper_on_gpu()


def test_whisper_download_shows_progress_and_can_be_cancelled(monkeypatch, tmp_path):
    import huggingface_hub
    from faster_whisper import utils

    from karaoke import align

    monkeypatch.setattr(utils, "download_model", lambda *a, **k: str(tmp_path))  # la carpeta está, pero sin el modelo
    sizes = {"config.json": 1000, "model.bin": 3_000_000_000, "README.md": 5}
    info = types.SimpleNamespace(siblings=[types.SimpleNamespace(rfilename=n, size=s) for n, s in sizes.items()])
    monkeypatch.setattr(huggingface_hub.HfApi, "model_info", lambda self, repo, files_metadata: info)
    monkeypatch.setattr(huggingface_hub.constants, "HF_HUB_CACHE", str(tmp_path))
    monkeypatch.setattr(huggingface_hub.constants, "HF_HUB_DISABLE_XET", False)
    got, said = [], []

    def download(repo, name, tqdm_class):
        got.append(name)
        with tqdm_class(total=sizes[name], unit="B", desc=name) as bar:
            for _ in range(4):
                bar.update(sizes[name] / 4)
            bar.refresh()

    monkeypatch.setattr(huggingface_hub, "hf_hub_download", download)
    import shutil
    from collections import namedtuple

    free = [10 ** 12]
    monkeypatch.setattr(shutil, "disk_usage", lambda p: namedtuple("U", "total used free")(1, 1, free[0]))
    align.fetch_whisper("large-v3", lambda p, m: said.append((round(p, 2), m)))
    assert got == ["config.json", "model.bin"]
    assert said[-1][0] == 1.0 and "3.0 GB" in said[-1][1] and any(p == 0.5 for p, _ in said)

    def cancel(p, m):
        if p > 0.4:
            raise InterruptedError

    with pytest.raises(InterruptedError):
        align.fetch_whisper("large-v3", cancel)
    free[0] = 1000
    from karaoke.pipeline import _disk_full

    with pytest.raises(OSError) as e:
        align.fetch_whisper("large-v3", cancel)
    assert _disk_full(e.value)
    (tmp_path / "model.bin").write_bytes(b"x")
    got.clear()
    align.fetch_whisper("large-v3", cancel)
    assert got == []


def test_a_card_too_small_is_not_waited_for(monkeypatch):
    from karaoke.gpu import Gpu, NoRoom

    g = Gpu(1.0)
    g.on = True
    g._empty = lambda: None
    monkeypatch.setattr("karaoke.gpu.time.sleep", lambda s: None)
    for total, never in ((12.0, False), (2.0, True)):
        g.total, g.free_gb = total, lambda: 0.5
        with pytest.raises(NoRoom) as e:
            g.ensure("voz", wait=0.01)
        assert e.value.never is never


def test_band_split_keeps_the_song_out_of_the_card():
    import torch

    from karaoke.ia import demucs

    seen = []

    class Net(torch.nn.Module):
        samplerate, segment = 44100, 0.5

        def __init__(self):
            super().__init__()
            self.p = torch.nn.Parameter(torch.ones(1))

        def forward(self, x):
            seen.append(tuple(x.shape))
            return torch.stack([x * k for k in (1.0, 0.5, 0.25, 0.0)], 1)

    mix = np.random.default_rng(0).normal(0, 0.1, (2, SR * 2 + 77)).astype(np.float32)
    mix -= mix.mean()
    out = demucs.split(Net(), mix, shifts=2, batch=3)
    assert all(s[2] == 22050 and s[0] <= 3 for s in seen)  # de a ventanas, nunca el tema entero
    for name, k in zip(demucs.SOURCES, (1.0, 0.5, 0.25, 0.0)):
        assert out[name].shape == mix.shape and np.abs(out[name] - mix * k).max() < 1e-5
