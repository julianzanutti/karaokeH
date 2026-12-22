"""4.0: tono y velocidad al instante, vueltas y cuentas justas, metrónomo, grabación y afinador."""
from __future__ import annotations

import ctypes as C
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
pytest.importorskip("karaoke.app.motor")
from karaoke.app.musico import PRE, grid  # noqa: E402
from test_motor import SR, flacs, level, m, render, tone, wait  # noqa: E402,F401


def song(m, d, stems, sr=SR):
    d.mkdir(parents=True, exist_ok=True)
    for n, x in stems.items():
        sf.write(str(d / f"{n}.flac"), np.stack([x, x], 1), sr, subtype="PCM_24")
    m.load(d, list(stems))
    wait(m)
    assert m.use()
    m.mix({})


def ticks(beats, sec, sr=SR, f=1500):
    """Golpes secos en esos momentos: sirven de regla para medir dónde cae cada cosa."""
    x = np.zeros(int(sec * sr))
    k = int(0.012 * sr)
    hit = 0.5 * np.sin(2 * np.pi * f * np.arange(k) / sr) * np.exp(-np.arange(k) / (0.003 * sr))
    for b in beats:
        i = int(round(b * sr))
        x[i:i + k] += hit[: max(0, min(k, len(x) - i))]
    return x


def onsets(x, sr=SR, thr=0.08, gap=0.05):
    y, out = np.abs(x), []
    for i in np.flatnonzero(y > thr):
        if not out or i - out[-1] > gap * sr:
            out.append(int(i))
    return np.array(out) / sr


def peak(x, sr=SR):
    w = np.abs(np.fft.rfft(x * np.hanning(len(x)), 1 << 19))
    return np.argmax(w) * sr / (1 << 19)


@pytest.mark.parametrize("semis,tempo", [(2, 1.0), (-3, 1.0), (0, 0.7), (0.25, 1.0), (4, 0.8), (-0.5, 1.2)])
def test_tone_and_speed(m, tmp_path, semis, tempo):
    song(m, tmp_path, {"other": tone(440, 8, SR, 0.3)})
    m.warp(semis, tempo)
    m.play()
    render(m, 1)
    a = m.position
    x = render(m, 2)[:, 0]
    assert 1200 * abs(np.log2(peak(x) / (440 * 2 ** (semis / 12)))) < 1.5  # en centésimas de semitono
    assert m.position - a == pytest.approx(2 * tempo, abs=0.1)  # el reloj de la PC mete unas milésimas acá
    assert level(x, peak(x)) == pytest.approx(0.3, rel=0.06)


def test_neutral_is_the_file_as_is(m, tmp_path):
    """Sin tocar tono ni velocidad no se procesa nada, y volver a neutro vuelve a lo de siempre."""
    rng = np.random.default_rng(3)
    x = np.convolve(rng.normal(0, 0.1, 6 * SR), np.ones(8) / 8, "same")
    song(m, tmp_path, {"other": x})
    m.play()
    render(m, 1)
    a = render(m, 1)
    m.seek(1)
    m.warp(3, 0.8)
    render(m, 0.5)
    m.warp(0, 1)
    render(m, 0.2)
    m.seek(1)
    render(m, 0.02)
    m.pause()
    render(m, 0.1)
    m.seek(1)
    m.play()
    b = render(m, 1)
    k = int(0.05 * SR)
    lag = max(range(-600, 601), key=lambda d: float(np.dot(a[k + 700:k + 9000, 0], b[k + 700 + d:k + 9000 + d, 0])))
    assert np.abs(a[k + 700:-700, 0] - b[k + 700 + lag:len(b) - 700 + lag, 0]).max() < 1e-4


def test_change_while_playing_has_no_hole(m, tmp_path):
    song(m, tmp_path, {"other": tone(300, 10, SR, 0.3)})
    m.play()
    render(m, 0.5)
    out = []
    for semis, tempo in ((0, 0.8), (2, 0.8), (2, 1.0), (0, 1.0), (-1, 0.6)):
        m.warp(semis, tempo)
        out.append(render(m, 0.4))
    x = np.concatenate(out)[:, 0]
    rms = np.sqrt(np.convolve(x ** 2, np.ones(480) / 480, "valid"))
    assert rms.min() > 0.7 * np.median(rms)


def test_hits_stay_in_place_at_other_speeds(m, tmp_path):
    beats = np.arange(0.5, 9.5, 0.5)
    song(m, tmp_path, {"drums": ticks(beats, 10)})
    for tempo in (0.6, 0.85, 1.25):
        m.warp(0, tempo)
        m.seek(0)
        m.play()
        got = onsets(render(m, 6)[:, 0])
        want = beats[: len(got)] / tempo
        assert len(got) >= 6
        err = (got - want) * 1000
        assert np.abs(err - np.median(err)).max() < 4, (tempo, err)
        assert abs(np.median(err)) < 8, (tempo, err)


def test_loop_is_exact_and_counts_laps(m, tmp_path):
    beats = np.arange(0.5, 9.5, 0.5)
    song(m, tmp_path, {"drums": ticks(beats, 10)})
    m.k.ke_loop(2.0, 4.0, 0.0, 0)
    m.seek(2.0)
    m.play()
    got = onsets(render(m, 7.9)[:, 0])
    gaps = np.diff(got)
    assert m.k.ke_laps() == 3
    assert np.abs(gaps - 0.5).max() < 0.004, gaps  # ni un hueco ni un golpe doble entre vueltas


def test_loop_with_count_metronome_and_speed_up(m, tmp_path):
    beats = [0.25 + 0.5 * i for i in range(20)]
    song(m, tmp_path, {"other": tone(300, 10, SR, 0.2)})
    m.beats(grid(beats), PRE * 4, 4)
    m.k.ke_metro(0, 0, 1.0)
    a, b = beats[4], beats[8]
    m.k.ke_loop(a, b, 2.0, 0)
    m.k.ke_lap_tempo(0.8)
    m.seek(a)
    m.play()
    x = render(m, 1.98)[:, 0]
    assert level(x[SR // 2:SR], 300) == pytest.approx(0.2, rel=0.05)
    assert m.k.ke_laps() == 0
    render(m, 0.02)
    assert m.k.ke_laps() == 1 and m.tempo == pytest.approx(0.8) and m.rolling
    y = render(m, 2.0 / 0.8 - 0.06)[:, 0]  # la cuenta: cuatro golpes y nada de música
    assert level(y, 300) < 0.004
    got = onsets(y, thr=0.03, gap=0.1)
    assert len(got) == 4 and np.abs(np.diff(got) - 0.5 / 0.8).max() < 0.004
    render(m, 0.2)
    z = render(m, 1)[:, 0]
    assert not m.rolling
    assert level(z, 300) == pytest.approx(0.2, rel=0.1)
    assert a < m.position < b


def test_count_before_the_very_start(m, tmp_path):
    beats = [0.4 + 0.5 * i for i in range(12)]
    song(m, tmp_path, {"other": tone(300, 6, SR, 0.2)})
    m.beats(grid(beats), PRE * 4, 4)
    m.k.ke_metro(0, 0, 1.0)
    m.seek(0, 2.0)
    assert m.position == pytest.approx(-2, abs=0.01)
    m.play()
    y = render(m, 1.95)[:, 0]
    got = onsets(y, thr=0.03, gap=0.1)
    assert np.abs(got - np.array([0.4, 0.9, 1.4, 1.9])).max() < 0.004
    render(m, 0.15)
    assert level(render(m, 0.5)[:, 0], 300) > 0.15


def test_metronome_sits_on_the_music(m, tmp_path):
    """El golpe del metrónomo y el de la batería caen juntos, a cualquier velocidad y aunque los menús estén mudos."""
    beats = [0.5 + 0.5 * i for i in range(16)]
    song(m, tmp_path, {"drums": ticks(beats, 9)})
    m.beats(grid(beats), PRE * 4, 4)
    m.k.ke_sfx_volume(0)
    for tempo in (1.0, 0.7):
        m.warp(0, tempo)
        m.k.ke_metro(0, 0, 1.0)
        m.seek(0)
        m.play()
        drums = onsets(render(m, 4)[:, 0], thr=0.05)
        m.k.ke_metro(1, 0, 1.0)
        m.mix({"drums": 0})
        m.seek(0)
        clicks = onsets(render(m, 4)[:, 0], thr=0.03, gap=0.1)[1:]  # el primero va antes del primer pulso
        m.mix({})
        n = min(len(drums), len(clicks))
        assert n >= 5
        assert np.abs(drums[:n] - clicks[:n]).max() < 0.008, (tempo, drums[:n] - clicks[:n])


def test_question_and_answer_goes_quiet_every_other_lap(m, tmp_path):
    song(m, tmp_path, {"other": tone(300, 10, SR, 0.2)})
    m.k.ke_loop(1.0, 2.0, 0.0, 1)
    m.seek(1.0)
    m.play()
    lv = [level(render(m, 1.0)[int(0.2 * SR):int(0.7 * SR), 0], 300) for _ in range(4)]
    assert lv[0] > 0.18 and lv[2] > 0.18 and lv[1] < 0.004 and lv[3] < 0.004


def test_records_music_and_voice_apart(m, tmp_path):
    song(m, tmp_path / "t", {"other": tone(300, 5, SR, 0.2)})
    v = m.k.ke_phone_open()
    m.k.ke_monitor(0, 0)  # no se escucha en los parlantes, pero queda grabada
    m.k.ke_guard(0, 1)
    m.fx(0, "off", None)
    f = tmp_path / "toma.pcm"
    assert m.k.ke_rec_start(str(f).encode()) == 0
    m.play()
    pcm = (tone(700, 2, SR, 0.3) * 32767).astype("<i2")
    for i in range(0, len(pcm) - 480, 480):
        m.k.ke_phone_push(v, pcm[i:i + 480].tobytes(), 480, SR)
        render(m, 0.01)
    secs = m.k.ke_rec_stop()
    x = np.fromfile(f, "<i2").reshape(-1, 4) / 32768
    assert secs == pytest.approx(1.99, abs=0.05) and len(x) == pytest.approx(secs * SR, abs=SR * 0.02)
    mid = x[SR // 2:SR * 3 // 2]
    assert level(mid[:, 0], 300) > 0.1 and level(mid[:, 0], 700) < 0.002
    assert np.sqrt(np.mean(mid[:, 2] ** 2)) == pytest.approx(0.3 * 0.7 / np.sqrt(2), rel=0.25)
    assert abs(peak(mid[:, 2]) - 700) < 5 and level(mid[:, 2], 300) < 0.002


@pytest.mark.parametrize("f", [41.2, 82.41, 110, 196, 329.63, 440])
def test_tuner_reads_each_string(m, f):
    v = m.k.ke_phone_open()
    m.k.ke_guard(0, 1)
    f *= 2 ** (13 / 1200)  # 13 centésimas alto
    t = np.arange(int(1.2 * SR)) / SR
    x = sum(a * np.sin(2 * np.pi * f * k * t) for k, a in ((1, .1), (2, .12), (3, .06), (4, .03)))
    pcm = (x * 32767).astype("<i2")
    for i in range(0, len(pcm) - 480, 480):
        m.k.ke_phone_push(v, pcm[i:i + 480].tobytes(), 480, SR)
        render(m, 0.01)
    lv = C.c_float()
    midi = m.k.ke_tuner(v, C.byref(lv))
    assert midi == pytest.approx(69 + 12 * np.log2(f / 440), abs=0.03) and lv.value > 0.02


def test_cost_with_everything_moving(m, tmp_path):
    import time
    flacs(tmp_path, 12)
    m.load(tmp_path, ["vocals", "drums", "bass", "other"])
    wait(m)
    m.use()
    m.warp(2, 0.8)
    m.play()
    render(m, 1)
    t = time.perf_counter()
    render(m, 3)
    cost = (time.perf_counter() - t) / 3
    print(f"1 s con otro tono y otra velocidad: {cost * 1000:.0f} ms")
    assert cost < 0.3
