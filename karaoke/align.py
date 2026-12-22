"""Sincronía palabra por palabra: Whisper sobre la voz separada + alineación con la letra.

Tres casos:
- Letra con tiempos por línea (LRC): Whisper corrige el desfase global (intros de videoclip) y da cada palabra.
- Letra sin tiempos: Whisper da los tiempos de cada línea y palabra.
- Sin letra: la letra es la transcripción de Whisper, cortada en líneas cortas.
"""
from __future__ import annotations

import statistics
import threading
from pathlib import Path
from typing import Any, Callable

from .lyrics import distribute, fill_line_ends, norm, split_words

_model = None
_model_name = ""
_on_gpu = False  # dónde quedó cargado de verdad
_fell_back = False  # está en el procesador solo porque la placa estaba ocupada
_model_lock = threading.Lock()


def unload_whisper() -> None:
    global _model
    with _model_lock:
        _model = None
    import gc

    gc.collect()  # CTranslate2 suelta la placa cuando se borra el modelo


def whisper_loaded() -> bool:
    return _model is not None


def whisper_on_gpu() -> bool:
    return _model is not None and _on_gpu


# ---------- Whisper ----------
def whisper_here(name: str) -> bool:
    """¿Ya está bajado (y no a medias)?"""
    from faster_whisper import utils

    try:
        return (Path(utils.download_model(name, local_files_only=True)) / "model.bin").exists()
    except Exception:  # noqa: BLE001 - no hay ni rastro
        return False


def fetch_whisper(name: str, say: Callable[[float, str], None]) -> None:
    """La primera vez baja el modelo (hasta 3 GB) avisando cuánto va. `say` puede cortar la bajada: después sigue desde
    donde quedó."""
    if whisper_here(name):
        return
    import shutil

    from faster_whisper import utils
    from huggingface_hub import HfApi, constants, hf_hub_download

    constants.HF_HUB_DISABLE_XET = True  # la bajada por pedazos (Xet) va en otro hilo: no se puede cortar desde acá
    repo = utils._MODELS.get(name, name)  # noqa: SLF001
    want = ("config.json", "preprocessor_config.json", "model.bin", "tokenizer.json", "vocabulary.")
    files = {f.rfilename: f.size or 0 for f in HfApi().model_info(repo, files_metadata=True).siblings
             if f.rfilename.startswith(want)}
    total = max(1, sum(files.values()))
    home = Path(constants.HF_HUB_CACHE)
    home.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(home).free < total * 1.2:
        raise OSError(28, "No space left on device")  # con el mensaje de siempre: "no queda lugar en el disco"
    done = 0

    class Bar:
        """Lo que usa huggingface_hub de tqdm: le va diciendo cuántos bytes bajaron."""

        def __init__(self, *_a: Any, initial: float = 0, **_k: Any):
            self.n = initial

        def update(self, n: float = 1) -> None:
            self.n += n
            p = min(1.0, (done + self.n) / total)
            say(p, f"Bajando el modelo que escucha la letra ({total / 1e9:.1f} GB, solo la primera vez): {p:.0%}")

        def __enter__(self) -> "Bar":
            return self

        def __exit__(self, *_a: Any) -> None:
            pass

        def __getattr__(self, _n: str) -> Any:  # set_description, refresh, close...
            return lambda *a, **k: None

    for n, size in sorted(files.items(), key=lambda x: x[1]):
        hf_hub_download(repo, n, tqdm_class=Bar)
        done += size


def load_whisper(name: str, device: str = "auto", say: Callable[[float, str], None] | None = None):
    global _model, _model_name, _on_gpu, _fell_back
    want = (name, device == "cpu")
    if say and not (whisper_loaded() and _model_name == want):
        fetch_whisper(name, say)
    fell = False
    if device != "cpu" and (not whisper_loaded() or _fell_back):
        from .gpu import NoRoom, gpu

        if whisper_loaded():
            if gpu.ensure("whisper", wait=0):  # la placa ya se desocupó: vuelve, que ahí tarda diez veces menos
                unload_whisper()
        else:
            try:
                gpu.ensure("whisper", wait=20)
            except NoRoom:
                device, fell = "cpu", True  # no hay lugar sin tocar el margen: con el procesador (más lento, pero no frena)
    with _model_lock:
        if _model is not None and _model_name != want:
            _model = None  # cambió en Ajustes: se carga el nuevo
        if _model is None:
            _model_name = want
            from .config import cuda_available, prepare_cuda_dlls

            prepare_cuda_dlls()
            from faster_whisper import WhisperModel

            _on_gpu = device == "cuda" or (device == "auto" and cuda_available())
            try:
                # int8_float16: la mitad de memoria que float16 (~1,6 GB) y casi la misma letra
                _model = WhisperModel(name, device="cuda" if _on_gpu else "cpu",
                                      compute_type="int8_float16" if _on_gpu else "int8")
            except Exception as e:
                if not _on_gpu:
                    raise
                _on_gpu, fell = False, "memory" in str(e).lower()
                _model = WhisperModel(name, device="cpu", compute_type="int8")
            _fell_back = fell
        return _model


def _language(model: Any, audio: Any) -> str | None:
    """Idioma del canto: se escuchan los 4 tramos de 30 s con más voz y se suman sus votos."""
    import numpy as np

    n = 30 * 16000
    parts = [audio[i:i + n] for i in range(0, max(1, len(audio) - n // 2), n)]
    parts = sorted(parts, key=lambda p: -float(np.mean(np.square(p))))[:4]
    votes: dict[str, float] = {}
    for p in parts:
        for lang, prob in model.detect_language(p)[2]:
            votes[lang] = votes.get(lang, 0.0) + prob
    return max(votes, key=votes.get) if votes else None


def transcribe(audio: Any, model_name: str, language: str | None = None, prompt: str | None = None,
               device: str = "auto", say: Callable[[float, str], None] | None = None) -> tuple[list[dict[str, Any]], str]:
    """audio: voz mono a 16 kHz. Devuelve (palabras [{w,start,end,p}], idioma)."""
    model = load_whisper(model_name, device, say)
    say = say or (lambda p, m: None)
    say(0.0, "La IA está escuchando la letra")
    if language is None:
        language = _language(model, audio)
    segments, info = model.transcribe(
        # Sin filtro VAD: con voz cantada descartaba la mitad de la letra (medido: 40 vs 85 de 87 palabras).
        audio, language=language or None, word_timestamps=True, vad_filter=False,
        condition_on_previous_text=False, initial_prompt=prompt[:600] if prompt else None, beam_size=5,
    )
    words = []
    for seg in segments:  # se transcribe a medida que se piden
        say(min(1.0, seg.end * 16000 / max(1, len(audio))), "La IA está escuchando la letra")
        for w in seg.words or []:
            txt = w.word.strip()
            if txt:
                words.append({"w": txt, "start": float(w.start), "end": float(w.end), "p": float(w.probability)})
    return words, info.language


# ---------- alineación ----------
def _sim(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if not a or not b:
        return 0.0
    if len(a) > 3 and len(b) > 3 and (a.startswith(b) or b.startswith(a)):
        return 0.8
    # Levenshtein normalizado
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
        prev = cur
    r = 1 - prev[-1] / max(len(a), len(b))
    return r if r >= 0.6 else 0.0


def align_tokens(ref: list[str], hyp: list[str]) -> dict[int, int]:
    """Needleman-Wunsch: índice en la letra -> índice en la transcripción (solo pares parecidos)."""
    n, m = len(ref), len(hyp)
    if not n or not m:
        return {}
    gap = -0.4
    score = [[0.0] * (m + 1) for _ in range(n + 1)]
    back = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        score[i][0] = i * gap
        back[i][0] = 1
    for j in range(1, m + 1):
        score[0][j] = j * gap
        back[0][j] = 2
    sim_cache: dict[tuple[str, str], float] = {}
    for i in range(1, n + 1):
        a = ref[i - 1]
        row, prow = score[i], score[i - 1]
        brow = back[i]
        for j in range(1, m + 1):
            key = (a, hyp[j - 1])
            s = sim_cache.get(key)
            if s is None:
                s = sim_cache[key] = _sim(*key)
            diag = prow[j - 1] + (s * 2 - 0.5 if s else -0.6)
            up = prow[j] + gap
            left = row[j - 1] + gap
            if diag >= up and diag >= left:
                row[j], brow[j] = diag, 0
            elif up >= left:
                row[j], brow[j] = up, 1
            else:
                row[j], brow[j] = left, 2
    out: dict[int, int] = {}
    i, j = n, m
    while i > 0 and j > 0:
        b = back[i][j]
        if b == 0:
            if sim_cache.get((ref[i - 1], hyp[j - 1]), 0) > 0:
                out[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif b == 1:
            i -= 1
        else:
            j -= 1
    return out


def _flatten(lines: list[dict[str, Any]]) -> tuple[list[str], list[tuple[int, int]]]:
    toks, where = [], []
    for li, ln in enumerate(lines):
        for wi, w in enumerate(split_words(ln["text"])):
            toks.append(norm(w))
            where.append((li, wi))
    return toks, where


def _interp_words(text: str, start: float, end: float, known: dict[int, tuple[float, float]]) -> list[dict]:
    """Palabras de una línea: las conocidas con su tiempo, las demás repartidas entre vecinas conocidas."""
    words = split_words(text)
    if not known:
        return distribute(text, start, end)
    times: list[list[float] | None] = [list(known[i]) if i in known else None for i in range(len(words))]
    i = 0
    while i < len(words):
        if times[i] is not None:
            i += 1
            continue
        j = i
        while j < len(words) and times[j] is None:
            j += 1
        left = times[i - 1][1] if i > 0 else max(start, (times[j][0] if j < len(words) else end) - 0.35 * (j - i))
        right = times[j][0] if j < len(words) else min(end, left + 0.35 * (j - i))
        if right <= left:
            right = left + 0.12 * (j - i)
        sub = distribute(" ".join(words[i:j]), left, right)
        for k, d in enumerate(sub):
            times[i + k] = [d["start"], d["end"]]
        i = j
    out = []
    for k, (w, t) in enumerate(zip(words, times)):
        s, e = t
        if k + 1 < len(words):
            e = min(e, times[k + 1][0])
        out.append({"w": w, "start": round(s, 3), "end": round(max(e, s + 0.05), 3)})
    return out


def align_lyrics(lines: list[dict[str, Any]], words: list[dict[str, Any]], synced: bool,
                 song_end: float) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Devuelve (líneas con palabras y tiempos, info del ajuste)."""
    toks, where = _flatten(lines)
    hyp = [norm(w["w"]) for w in words]
    match = align_tokens(toks, hyp)
    info: dict[str, Any] = {"matched": len(match), "words": len(toks), "offset": 0.0, "mode": "plain"}
    per_line: dict[int, dict[int, tuple[float, float]]] = {}
    for ti, hi in match.items():
        li, wi = where[ti]
        per_line.setdefault(li, {})[wi] = (words[hi]["start"], words[hi]["end"])

    out = [{"text": ln["text"], "start": ln.get("start"), "end": None} for ln in lines]
    coverage = len(match) / max(1, len(toks))

    if synced:
        diffs = [per_line[li][0][0] - out[li]["start"] for li in per_line if 0 in per_line[li]]
        offset = statistics.median(diffs) if len(diffs) >= 3 else 0.0
        resid = [abs(d - offset) for d in diffs]
        # LRCLIB lo marca gente a mano: ±1-2 s es normal. Solo si la mitad de las líneas está a más de 3 s
        # se asume que la letra es de otra versión del tema y se usan solo los tiempos de Whisper.
        consistent = len(diffs) < 3 or sum(r > 3.0 for r in resid) / len(resid) <= 0.5
        info.update(offset=round(offset, 3), mode="synced", consistent=consistent)
        if consistent:
            for li, ln in enumerate(out):
                ln["start"] = round(ln["start"] + offset, 3)
            # Cada línea arranca donde Whisper oyó su primera palabra, si está a menos de 3 s de lo que dice el
            # LRC. Medido en dos temas: los arranques de Whisper coinciden mejor con la voz que los de LRCLIB.
            refined = 0
            for li, ln in enumerate(out):
                k = per_line.get(li, {})
                prev = out[li - 1]["start"] if li else -1.0
                if 0 in k and abs(k[0][0] - ln["start"]) <= 3.0 and k[0][0] > prev + 0.2:
                    ln["start"] = round(k[0][0], 3)
                    refined += 1
            info["refined"] = refined
            _monotonic(out, song_end)
            for li, ln in enumerate(out):
                nxt = out[li + 1]["start"] if li + 1 < len(out) else song_end
                known = {wi: t for wi, t in per_line.get(li, {}).items()
                         if ln["start"] - 1.0 <= t[0] <= nxt + 0.5}
                if known:
                    last = max(known)
                    ln["end"] = round(min(max(t[1] for t in known.values()) + 0.35 * (len(split_words(ln["text"])) - 1 - last), nxt - 0.02), 3)
                    if ln["end"] <= ln["start"]:
                        ln["end"] = None
                ln["_known"] = known
            fill = [ln for ln in out]
            fill_line_ends(fill, song_end)  # completa fines faltantes
            for ln in out:
                ln["words"] = _interp_words(ln["text"], ln["start"], ln["end"], ln.pop("_known"))
            return out, info
        info["mode"] = "retimed"  # la letra sincronizada es de otra versión: se usan los tiempos de Whisper

    if coverage < 0.15 and not synced:
        info["mode"] = "unaligned"
    # Sin tiempos confiables: cada línea toma sus tiempos de las palabras encontradas.
    for li, ln in enumerate(out):
        known = per_line.get(li, {})
        if known:
            first, last = min(known), max(known)
            nw = len(split_words(ln["text"]))
            ln["start"] = round(max(0.0, known[first][0] - 0.3 * first), 3)
            ln["end"] = round(known[last][1] + 0.3 * (nw - 1 - last), 3)
        else:
            ln["start"] = ln["end"] = None
    # Líneas sin ninguna palabra reconocida: se reparten en el hueco entre vecinas.
    i = 0
    while i < len(out):
        if out[i]["start"] is not None:
            i += 1
            continue
        j = i
        while j < len(out) and out[j]["start"] is None:
            j += 1
        left = out[i - 1]["end"] if i > 0 else max(0.0, (out[j]["start"] if j < len(out) else song_end) - 3.0 * (j - i))
        right = out[j]["start"] if j < len(out) else min(song_end, left + 3.0 * (j - i))
        step = max(0.5, (right - left) / (j - i))
        for k in range(i, j):
            out[k]["start"] = round(left + step * (k - i), 3)
            out[k]["end"] = round(left + step * (k - i + 1) - 0.05, 3)
        i = j
    for li, ln in enumerate(out):
        nxt = out[li + 1]["start"] if li + 1 < len(out) else song_end
        if ln["end"] > nxt:
            ln["end"] = round(max(ln["start"] + 0.3, nxt - 0.02), 3)
        ln["words"] = _interp_words(ln["text"], ln["start"], ln["end"], per_line.get(li, {}))
    return out, info


def lyrics_match_ratio(lines: list[dict[str, Any]], words: list[dict[str, Any]]) -> float:
    """Qué parte de la letra reconoció Whisper (sirve para detectar la letra de otro tema)."""
    toks, _ = _flatten(lines)
    if not toks:
        return 0.0
    return len(align_tokens(toks, [norm(w["w"]) for w in words])) / len(toks)


def lines_from_ctc(texts: list[str], ctc_words: list[list[dict[str, Any]]], song_end: float,
                   min_conf: float = -8.0) -> list[dict[str, Any]]:
    """Arma las líneas con los tiempos de la alineación forzada (karaoke/ctc.py).

    Las palabras que el alineador no ubicó con confianza se reparten entre sus vecinas.
    """
    known_by_line: list[dict[int, tuple[float, float]]] = []
    for ws in ctc_words:
        known_by_line.append({i: (w["start"], w["end"]) for i, w in enumerate(ws)
                              if "start" in w and w.get("conf", 0) > min_conf})
    out: list[dict[str, Any]] = []
    for text, known in zip(texts, known_by_line):
        nw = len(split_words(text))
        if known:
            first, last = min(known), max(known)
            out.append({"text": text, "start": round(max(0.0, known[first][0] - 0.3 * first), 3),
                        "end": round(known[last][1] + 0.3 * (nw - 1 - last), 3)})
        else:
            out.append({"text": text, "start": None, "end": None})
    i = 0
    while i < len(out):  # líneas sin ninguna palabra ubicada: al hueco entre vecinas
        if out[i]["start"] is not None:
            i += 1
            continue
        j = i
        while j < len(out) and out[j]["start"] is None:
            j += 1
        left = out[i - 1]["end"] if i > 0 else max(0.0, (out[j]["start"] if j < len(out) else song_end) - 3.0 * (j - i))
        right = out[j]["start"] if j < len(out) else min(song_end, left + 3.0 * (j - i))
        step = max(0.5, (right - left) / (j - i))
        for k in range(i, j):
            out[k]["start"] = round(left + step * (k - i), 3)
            out[k]["end"] = round(left + step * (k - i + 1) - 0.05, 3)
        i = j
    _monotonic(out, song_end)
    for li, ln in enumerate(out):
        nxt = out[li + 1]["start"] if li + 1 < len(out) else song_end
        ln["end"] = round(max(ln["start"] + 0.3, min(ln["end"], nxt - 0.02)), 3)
        known = {wi: t for wi, t in known_by_line[li].items() if ln["start"] - 0.5 <= t[0] <= ln["end"] + 0.5}
        ln["words"] = _interp_words(ln["text"], ln["start"], ln["end"], known)
    return out


def heard(words: list[list[dict[str, Any]]], avail: float) -> int:
    """Cuántas líneas, desde el principio, ya se oyeron enteras."""
    for n, ws in enumerate(words):
        timed = [w for w in ws if "start" in w]
        if not timed or timed[-1]["end"] > avail - 1.5:
            return n
    return len(words)


def lines_partial(lines: list[dict[str, Any]], words: list[list[dict[str, Any]]], synced: bool, avail: float,
                  song_end: float) -> list[dict[str, Any]] | None:
    """Letra para empezar a cantar con el tema a medio separar: las líneas que ya se oyeron van con tiempos exactos;
    las que faltan, con los de internet corridos lo mismo que las primeras. None = no alcanza para empezar."""
    n = heard(words, avail)
    sure = [w["conf"] for ws in words[:n] for w in ws if "conf" in w]
    if len(sure) >= 8 and statistics.median(sure) < -2.0:
        return None  # lo que se oye no es esta letra: mejor esperar a revisarla entera
    good = lines_from_ctc([ln["text"] for ln in lines[:n]], words[:n], avail) if n else []
    if not synced:
        # sin tiempos de internet hace falta haber oído un buen tramo
        return good if n >= 4 and good[-1]["end"] > avail * 0.5 else None
    diffs = [g["start"] - ln["start"] for g, ln in zip(good, lines)]
    offset = statistics.median(diffs) if len(diffs) >= 2 else 0.0
    if len(diffs) >= 3 and statistics.median(abs(x - offset) for x in diffs) > 2.5:
        return None  # la letra sincronizada es de otra versión del tema
    floor = good[-1]["end"] + 0.05 if good else 0.0
    rest = [{"text": ln["text"], "start": max(round(ln["start"] + offset, 3), floor), "end": None} for ln in lines[n:]]
    if rest:
        _monotonic(rest, song_end)
        fill_line_ends(rest, song_end)
    return good + rest


def _monotonic(out: list[dict[str, Any]], song_end: float) -> None:
    """Ninguna línea puede empezar antes que la anterior: las desordenadas van al medio de sus vecinas."""
    for li in range(1, len(out)):
        if out[li]["start"] <= out[li - 1]["start"] + 0.2:
            nxt = next((out[j]["start"] for j in range(li + 1, len(out)) if out[j]["start"] > out[li - 1]["start"] + 0.4),
                       song_end)
            out[li]["start"] = round((out[li - 1]["start"] + nxt) / 2 if nxt > out[li - 1]["start"] + 0.4
                                     else out[li - 1]["start"] + 0.2, 3)


def lines_from_words(words: list[dict[str, Any]], max_words: int = 8, gap: float = 0.8) -> list[dict[str, Any]]:
    """Corta la transcripción en líneas cantables: por silencios, puntuación o largo."""
    lines: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []
    for w in words:
        if cur and (w["start"] - cur[-1]["end"] > gap or len(cur) >= max_words or w["end"] - cur[0]["start"] > 6.0):
            lines.append(cur)
            cur = []
        cur.append(w)
        if w["w"].endswith((".", "?", "!", ",")) and len(cur) >= 3:
            lines.append(cur)
            cur = []
    if cur:
        lines.append(cur)
    out = []
    for ws in lines:
        out.append({
            "text": " ".join(x["w"] for x in ws),
            "start": round(ws[0]["start"], 3),
            "end": round(ws[-1]["end"], 3),
            "words": [{"w": x["w"], "start": round(x["start"], 3), "end": round(x["end"], 3)} for x in ws],
        })
    return out
