"""Pruebas del motor de sonido sin placa: se le pide el sonido a mano y se mide."""
from __future__ import annotations

import ctypes as C
import sys
import time
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
pytest.importorskip("karaoke.app.motor")
from karaoke.app.motor import Motor  # noqa: E402

SR = 48000


@pytest.fixture()
def m():
    x = Motor()
    x.k.ke_monitor(0, 0)
    yield x
    x.close()


def render(m, sec):
    n = int(sec * SR)
    buf = np.zeros(n * 2, np.float32)
    m.k.ke_render(buf.ctypes.data_as(C.POINTER(C.c_float)), n)
    return buf.reshape(-1, 2)


def tone(f, sec, sr=44100, a=0.2):
    return a * np.sin(2 * np.pi * f * np.arange(int(sec * sr)) / sr)


def level(x, f, sr=SR):
    t = np.arange(len(x)) / sr
    return 2 * abs(np.mean(x * np.exp(-2j * np.pi * f * t)))


def wait(m, state=1):
    for _ in range(300):
        if m.load_state()[0] == state:
            return
        time.sleep(0.02)
    raise AssertionError(m.load_state())


def flacs(d, sec=4):
    d.mkdir(parents=True, exist_ok=True)
    for n, f in (("vocals", 500), ("drums", 1000), ("bass", 2000), ("other", 9000)):
        x = tone(f, sec)
        sf.write(str(d / f"{n}.flac"), np.stack([x, x], 1), 44100, subtype="PCM_16")


def test_stems_mix_knobs_and_clean_resampling(m, tmp_path):
    flacs(tmp_path)
    m.load(tmp_path, m.pick(["vocals", "drums", "bass", "other"]))
    wait(m)
    m.mix({"guide": 0.5, "drums": 0})
    assert m.use()
    assert m.duration == pytest.approx(4, abs=0.01)
    m.play()
    render(m, 0.5)
    x = render(m, 1)[:, 0]
    assert level(x, 500) == pytest.approx(0.1, rel=0.03)
    assert level(x, 1000) < 1e-3
    assert level(x, 9000) == pytest.approx(0.2, rel=0.03)
    resto = x - sum(2 * np.real(np.mean(x * np.exp(-2j * np.pi * f * (t := np.arange(len(x)) / SR)))
                                * np.exp(2j * np.pi * f * t)) for f in (500, 2000, 9000))
    assert np.std(resto) < 2e-3  # sin ruido de conversión
    render(m, 3)
    assert m.ended and not m.playing


def test_pause_seek_position(m, tmp_path):
    flacs(tmp_path)
    m.load(tmp_path, ["vocals"])
    wait(m)
    m.use()
    m.seek(2.0)
    assert m.position == pytest.approx(2.0, abs=0.01)
    m.play()
    render(m, 0.5)
    assert m.position == pytest.approx(2.5, abs=0.12)
    m.pause()
    render(m, 0.1)
    assert np.abs(render(m, 0.2)).max() < 1e-4
    p = m.position
    render(m, 0.5)
    assert m.position == p


def test_follow_growing_files_then_swap(m, tmp_path):
    live = tmp_path / "live"
    live.mkdir()
    x = (tone(500, 4) * 32767).astype("<i2")
    pcm = np.stack([x, x], 1).tobytes()
    fs = [open(live / f"{n}.pcm", "wb", buffering=0) for n in ("vocals", "instrumental")]
    half = 44100 * 2 * 4
    for f in fs:
        f.write(pcm[:half])
    m.follow(live, 4.0)
    wait(m)
    m.use()
    assert m.duration == pytest.approx(4, abs=0.01)
    assert 1.9 < m.available < 2.0
    m.play()
    render(m, 1.9)
    assert not m.waiting
    render(m, 0.3)
    assert m.waiting and m.playing  # no se corta: espera
    for f in fs:
        f.write(pcm[half:])
        f.close()
    for _ in range(100):
        if m.available > 3.9:
            break
        time.sleep(0.02)
    render(m, 0.2)
    assert not m.waiting
    flacs(tmp_path / "stems")
    m.load(tmp_path / "stems", ["vocals", "drums", "bass", "other"])
    wait(m)
    pos = m.position
    assert m.use(keep=True)
    render(m, 0.3)
    y = render(m, 0.3)[:, 0]
    assert m.position > pos  # siguió en el mismo lugar
    assert level(y, 1000) == pytest.approx(0.2, rel=0.1)
    for _ in range(3):  # descartar y volver a cargar no rompe nada
        m.unload()
        m.load(tmp_path / "stems", ["vocals"])
        wait(m)
        m.use()


def push(m, v, x, sr=48000, block=480):
    """Manda la voz y pide sonido a la vez, como en vivo."""
    out = []
    pcm = (np.clip(x, -1, 1) * 32767).astype("<i2")
    for i in range(0, len(pcm) - block, block):
        m.k.ke_phone_push(v, pcm[i:i + block].tobytes(), block, sr)
        out.append(render(m, block / sr))
    return np.concatenate(out)


def test_voice_monitor_pitch_and_gate(m):
    v = m.k.ke_phone_open()
    m.k.ke_monitor(1, 0)
    m.k.ke_guard(0, 1)
    m.fx(0.35, "off", None)
    y = push(m, v, tone(220, 1.5, SR, 0.2))
    assert level(y[-SR // 2:, 0], 220) == pytest.approx(0.2, rel=0.12)
    m.k.ke_test_analyze()
    midi, lv = m.read(v)
    assert midi == pytest.approx(57, abs=0.1) and lv > 0.1
    y = push(m, v, np.random.default_rng(1).normal(0, 0.001, SR * 2))  # ruido de fondo: se cierra
    assert np.std(y[-SR // 2:]) < 1e-4
    assert m.k.ke_voice_underruns(v) <= 1


def test_autotune_moves_to_the_song_note(m):
    v = m.k.ke_phone_open()
    m.k.ke_monitor(1, 0)
    m.k.ke_guard(0, 1)
    m.fx(0, "hard", None)
    m.k.ke_ref(57.0)  # La 220 Hz
    y = push(m, v, tone(227, 2, SR, 0.2))[-SR:, 0]  # medio desafinado
    assert level(y, 220) > 2 * level(y, 227)


def test_feedback_gets_notched(m):
    v = m.k.ke_phone_open()
    m.k.ke_monitor(1, 0)
    m.fx(0, "off", None)
    m.k.ke_guard(1, 1)
    x = tone(2500, 3, SR, 0.1)
    pcm = (x * 32767).astype("<i2")
    out = []
    for i in range(0, len(pcm) - 480, 480):
        m.k.ke_phone_push(v, pcm[i:i + 480].tobytes(), 480, SR)
        out.append(render(m, 0.01))
        if i % 2400 == 0:
            time.sleep(0.03)
    y = np.concatenate(out)[:, 0]
    assert m.k.ke_howls(None) >= 1
    assert level(y[-SR // 4:], 2500) < 0.4 * level(y[SR // 10:SR // 3], 2500)


def test_loud_mix_never_clips(m, tmp_path):
    x = tone(300, 2, a=0.95)
    for n in ("vocals", "instrumental"):
        sf.write(str(tmp_path / f"{n}.flac"), np.stack([x, x], 1), 44100, subtype="PCM_16")
    m.load(tmp_path, ["vocals", "instrumental"])
    wait(m)
    m.use()
    m.play()
    render(m, 0.5)
    assert np.abs(render(m, 1)).max() < 0.97


def test_sfx_and_cpu_cost(m, tmp_path):
    m.k.ke_sfx_volume(0.5)
    m.sfx("select")
    assert np.abs(render(m, 0.1)).max() > 0.01
    flacs(tmp_path, 30)
    m.load(tmp_path, ["vocals", "drums", "bass", "other"])
    wait(m)
    m.use()
    m.play()
    vs = [m.k.ke_phone_open() for _ in range(4)]
    m.k.ke_monitor(1, 0.3)
    m.fx(0.3, "soft", None)
    for v in vs:
        m.k.ke_phone_push(v, (tone(200, 1, SR) * 32767).astype("<i2").tobytes(), SR, SR)
    t = time.perf_counter()
    render(m, 1)
    cost = time.perf_counter() - t
    print(f"1 s con 4 pistas y 4 voces con afinador: {cost * 1000:.0f} ms")
    assert cost < 0.25
