"""Modo músico: teoría de acordes, cifrados, pulso y práctica (sin internet ni placa de video)."""
import numpy as np

from karaoke import acordes as A
from karaoke import teoria as K
from karaoke.app import musico as M


def test_parse_and_transpose():
    assert K.parse("F#m7/C#") == (6, "m7", 1)
    assert K.parse("Bbmaj7") == (10, "maj7", None)
    assert K.parse("Solm") == (7, "m", None)
    assert K.parse("Intro") is None and K.parse("x2") is None and K.parse("Am7b5") == (9, "m7b5", None)
    assert K.transpose("Bm", 2) == "C#m"
    assert K.transpose("Bm", 1, flats=True) == "Cm"
    assert K.transpose("G/B", -2, flats=True) == "F/A"
    assert K.transpose("C", 0, latin=True, flats=False) == "Do"
    assert K.transpose("F#m", 0, latin=True, flats=False) == "Fa#m"
    assert K.notes("D") == [2, 6, 9]


def test_shapes():
    assert K.guitar("G")["frets"] == [3, 2, 0, 0, 0, 3]
    f = K.guitar("F#m")  # cejilla en el 2 con forma de Mi menor
    assert f["frets"] == [2, 4, 4, 2, 2, 2] and f["barre"] == 2
    b = K.guitar("Bb")  # forma de La con cejilla en el 1
    assert b["frets"] == [-1, 1, 3, 3, 3, 1]
    assert sorted(k % 12 for k in K.piano("Am")) == [0, 4, 9]
    assert K.bass_fret(K.bass_note("A")) == (1, 0)
    for r in range(12):  # todos los acordes comunes tienen forma
        for q in ("", "m", "7", "m7", "maj7", "sus4", "dim"):
            assert K.guitar(K.SHARP[r] + q).get("frets"), K.SHARP[r] + q


def test_ultimate_guitar_sheet():
    html = '<div class="js-store" data-content="{&quot;store&quot;:{&quot;page&quot;:{&quot;data&quot;:{&quot;tab_view&quot;:{&quot;meta&quot;:{&quot;capo&quot;:2},&quot;wiki_tab&quot;:{&quot;content&quot;:&quot;[Verse]\\n[tab][ch]Am[/ch]      [ch]G[/ch]\\nHola que tal[/tab]\\n[ch]C[/ch] [ch]F[/ch] x2&quot;}}}}}}"></div>'

    class R:
        text = html

    class C:
        def get(self, url):
            return R()

    s = A.fetch_ug("x", C())
    assert s["capo"] == 2
    kinds = [ln["kind"] for ln in s["lines"]]
    assert kinds == ["section", "sung", "chords"]
    assert [c["n"] for c in s["lines"][1]["chords"]] == ["Am", "G"]
    assert s["lines"][1]["chords"][1]["col"] == 8


def test_lacuerda_sheet():
    page = "<div id=t_body><PRE>Intro:\n<A>Bm</A>-<A>G</A>\n<A>Bm</A>      <A>G</A>\nElla durmio al calor</PRE>"
    s = A.fetch_lacuerda(page)
    assert s["lines"][0]["kind"] == "section"
    assert s["lines"][-1]["kind"] == "sung" and s["lines"][-1]["text"].startswith("Ella")


def test_beats_and_chords_from_synthetic_audio():
    sr = A.SR
    bpm, n = 120, 32
    t = np.arange(int(sr * n * 0.5)) / sr
    drums = np.zeros_like(t)
    for k in range(n):  # un golpe por pulso
        i = int(k * 0.5 * sr)
        drums[i:i + 300] += np.hanning(600)[300:] * np.random.default_rng(k).normal(0, 1, 300)
    env = A.onset_env(drums.astype(np.float32))
    got_bpm, beats = A.beats_of(env)
    assert abs(got_bpm - bpm) < 4 or abs(got_bpm - bpm * 2) < 6
    # cuatro compases de La menor y cuatro de Do mayor
    def chord(notes, dur):
        tt = np.arange(int(sr * dur)) / sr
        return sum(np.sin(2 * np.pi * 220 * 2 ** ((m - 9) / 12) * tt) for m in notes)
    x = np.concatenate([chord([9, 12, 16], 8), chord([12, 16, 19], 8)]).astype(np.float32)
    C = A.chroma(x)
    F, starts = A.sync(A._norm_rows(C), np.arange(0, 16, 0.5))
    path, conf = A.detect(F, A.generic_vocab())
    names = [A.generic_vocab()[k] for k in path]
    assert names[2] == "Am" and names[-3] == "C"


def test_practice_loop_and_clicks():
    p = M.Practice()
    assert p.mark(10.0) == "a" and not p.looping
    assert p.mark(14.0) == "b" and p.looping and (p.a, p.b) == (10.0, 14.0)
    assert p.mark(15.0) == "off" and not p.looping
    p.metro = True
    p.reset(0.0)
    beats = [0.0, 0.5, 1.0, 1.5, 2.0]
    assert p.clicks(beats, 0, 0.0) == [(0.0, True)]
    assert p.clicks(beats, 0, 0.45) == [(0.5, False)]
    assert p.clicks(beats, 0, 0.46) == []  # ya programado: no se repite


def test_chords_view_transposed_with_capo():
    data = {"key": "Bm", "bpm": 126, "beats": [0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5], "downbeat": 0,
            "chords": [{"t": 0, "e": 2, "n": "Bm"}, {"t": 2, "e": 4, "n": "G"}],
            "sheet": {"lines": [{"kind": "section", "text": "Chorus", "t": 0},
                                {"kind": "chords", "text": "Bm  G", "t": 0, "chords": [{"col": 0, "n": "Bm"}, {"col": 4, "n": "G"}]}]}}
    ch = M.Chords(data, shift=1, capo=1)
    v = ch.view()
    assert [s["n"] for s in v["segs"]] == ["Cm", "Ab"]
    assert v["shapes"]["Cm"]["guitar"]["frets"] == K.guitar("Bm")["frets"]  # con cejilla en el 1 se toca forma de Si menor
    assert v["sheet"][0]["text"] == "Estribillo" and v["sheet"][1]["bare"] == ""
    assert ch.at(2.5) == 1 and ch.beat_at(1.1)[:2] == (2, 0)
    assert ch.section_span(1.0, 10.0) == (0, 10.0)
    assert M.Chords(data, latin=True).view()["segs"][0]["n"] == "Sim"
