"""Las reglas en Python dan lo mismo que las de la versión web, y los mandos llegan como acciones."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from karaoke.app import juego as J  # noqa: E402

SONGS = next((p for p in (ROOT / "library/songs", ROOT.parent / "library/songs") if p.exists()), None)


def song():
    words = lambda t, s: [{"w": w, "start": s + i * 0.5, "end": s + i * 0.5 + 0.4} for i, w in enumerate(t.split())]  # noqa: E731
    lines = [{"text": t, "start": s, "end": s + 2, "words": words(t, s)} for t, s in
             (("uno dos tres cuatro", 1), ("otra linea mas larga", 4), ("el estribillo que vuelve", 10),
              ("una mas por aca", 13), ("el estribillo que vuelve", 19))]
    midi = [0] * 1100
    for ln in lines:
        for i in range(int(ln["start"] / 0.02), int(ln["end"] / 0.02)):
            midi[i] = 600 + 20 * (int(i * 0.02 * 2) % 3)
    return lines, {"hop": 0.02, "midi": midi}


def sing(perf, note, n=1, upto=1e9):
    open_, t, rated = set(), 0.0, []
    while t < min(upto, 22):
        perf.step([(note(perf.ref_at(t)), t)] * n, 1 / 60)
        li = perf.line_at(t)
        if li >= 0:
            open_.add(li)
        for o in [o for o in open_ if t > perf.lines[o]["end"] + 0.3]:
            open_.discard(o)
            rated += perf.close_line(o)
        t += 1 / 60
    return rated


def test_perfect_octave_and_silent_singers():
    lines, pitch = song()
    own = J.owners(lines, "solo", 1)
    p = J.Performance(lines, pitch, [{}], own)
    rated = sing(p, lambda r: None if r is None else r - 12)  # una octava abajo vale igual
    assert p.score(0) > 9800 and all(r["key"] == "perfect" for r in rated) and len(rated) == 5
    st = p.stats(0)
    assert st["combo"] == 5 and st["stars"] == 5 and st["golden"] == st["goldenTotal"]
    p = J.Performance(lines, pitch, [{}], own)
    sing(p, lambda r: None)
    assert p.score(0) == 0
    p = J.Performance(lines, pitch, [{}], own)
    sing(p, lambda r: None if r is None else r + 5)
    assert p.score(0) < 300


def test_lyrics_update_in_the_middle_keeps_the_score():
    lines, pitch = song()
    half = {"hop": 0.02, "midi": pitch["midi"][:500], "partial": True, "total": 22.0}
    p = J.Performance(lines, half, [{}], J.owners(lines, "solo", 1))
    sing(p, lambda r: r, upto=8)
    hit = p.p[0].hit
    assert p.score(0) < 6000  # no se infla porque falten notas
    p.update(lines, pitch, J.owners(lines, "solo", 1))
    assert p.p[0].hit == hit and 1000 < p.score(0) < 6000


def test_duet_and_relay_parts():
    lines, pitch = song()
    parts = J.auto_parts(lines, "line")
    assert parts == ["a", "b", "a", "b", "a"]
    own = J.owners(lines, "duo", 2, parts=["a", "b", "ab", "a", "b"])
    assert own == [[0], [1], [0, 1], [0], [1]]
    p = J.Performance(lines, pitch, [{}, {}], own)
    sing(p, lambda r: r, n=2)
    assert p.score(0) > 9800 and p.score(1) > 9800  # cada uno se mide solo en lo suyo
    assert J.owners(lines, "relay", 3, relay="line") == [[0], [1], [2], [0], [1]]


@pytest.mark.skipif(not SONGS, reason="sin temas reales")
def test_same_rules_as_the_web_version():
    """Con temas de verdad: mismas partes, mismas barras, misma dificultad y mismo puntaje que game.js."""
    web = ROOT / "web/static/game.js"
    if not web.exists():
        web = next(iter(sorted([*ROOT.glob("backup-2.1/web/static/game.js"), *ROOT.glob("../backup-2.1/web/static/game.js")])), None)
    if not web:
        pytest.skip("sin la versión web")
    d = next(d for d in sorted(SONGS.iterdir()) if (d / "lyrics.json").exists() and (d / "pitch.json").exists())
    js = f"""
import {{readFileSync}} from 'node:fs'; import * as G from {json.dumps(web.resolve().as_uri())};
const d={json.dumps(str(d))}; const L=JSON.parse(readFileSync(d+'/lyrics.json')).lines, P=JSON.parse(readFileSync(d+'/pitch.json'));
const own=G.owners(L,'duo',2,{{split:'stanza',pitch:P}});
const pf=new G.Performance({{lines:L,pitch:P,players:[{{difficulty:'normal'}},{{difficulty:'dificil'}}],own}});
for(let t=0;t<120;t+=1/30){{const r=pf.refAt(t);const m=r==null?null:r+(Math.floor(t)%3)*0.7;pf.step([{{midi:m,t}},{{midi:m,t}}],1/30);
 if(Math.round(t*30)%90===0)pf.closeLine(pf.lineIndexAt(t));}}
console.log(JSON.stringify({{reg:G.autoParts(L,'register',P),st:G.autoParts(L,'stanza',P),own,diff:G.songDifficulty(P,L),n:pf.segs.length,s:[pf.score(0),pf.score(1)],ac:[pf.stats(0).accuracy,pf.stats(1).accuracy]}}));"""
    r = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, encoding="utf-8")
    if r.returncode:
        pytest.skip("node no disponible: " + r.stderr[-200:])
    w = json.loads(r.stdout)
    L = json.loads((d / "lyrics.json").read_text(encoding="utf-8"))["lines"]
    P = json.loads((d / "pitch.json").read_text(encoding="utf-8"))
    assert J.auto_parts(L, "register", P) == w["reg"] and J.auto_parts(L, "stanza", P) == w["st"]
    own = J.owners(L, "duo", 2, split="stanza", pitch=P)
    assert own == w["own"] and J.song_difficulty(P, L) == w["diff"]
    pf = J.Performance(L, P, [{"difficulty": "normal"}, {"difficulty": "dificil"}], own)
    assert abs(len(pf.segs) - w["n"]) <= 1
    for i in range(3600):
        t = i / 30
        ref = pf.ref_at(t)
        m = None if ref is None else ref + (int(t) % 3) * 0.7
        pf.step([(m, t), (m, t)], 1 / 30)
        if i % 90 == 0:
            pf.close_line(pf.line_at(t))
    for k in (0, 1):
        assert pf.score(k) == pytest.approx(w["s"][k], abs=90)
        assert pf.stats(k)["accuracy"] == pytest.approx(w["ac"][k], abs=1)


def test_pad_actions_with_a_virtual_controller():
    pytest.importorskip("sdl2")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication

    from karaoke.app.mandos import Pads, family

    assert family(4, "PS4 Controller") == "ps" and family(2, "Xbox One") == "xbox"
    app = QGuiApplication.instance() or QGuiApplication([])  # con letras: la comparte la prueba del PDF
    pads, got, kinds = Pads(), [], []
    pads.action.connect(got.append, Qt.DirectConnection)
    pads.changed.connect(lambda f, n: kinds.append((f, n)), Qt.DirectConnection)
    pads.start()
    time.sleep(1.5)
    sdl = getattr(pads, "sdl", None)
    if not sdl:
        pads.stop()
        pytest.skip("sin SDL")
    i = sdl.SDL_JoystickAttachVirtual(1, 6, 15, 0)
    j = sdl.SDL_JoystickOpen(i)
    time.sleep(0.4)
    for b in (0, 11, 9):
        sdl.SDL_JoystickSetVirtualButton(j, b, 1)
        time.sleep(0.12)
        sdl.SDL_JoystickSetVirtualButton(j, b, 0)
        time.sleep(0.1)
    sdl.SDL_JoystickSetVirtualAxis(j, 0, 32767)
    time.sleep(0.7)
    sdl.SDL_JoystickSetVirtualAxis(j, 0, 0)
    time.sleep(0.1)
    pads.stop()
    del app
    assert kinds and kinds[0][1] >= 1
    seq = [a for a in got if a != "right"]
    assert seq[:3] == ["ok", "up", "lb"]
    assert 3 <= got.count("right") <= 6  # mantener apretado repite
