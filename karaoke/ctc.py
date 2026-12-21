"""Alineación forzada: ubica cada palabra de una letra conocida en la voz separada, con precisión de ~20 ms.

Usa el modelo MMS de Meta entrenado para alinear (wav2vec2 + CTC, 1100 idiomas, letras a-z) y el algoritmo de
Viterbi sobre CTC escrito acá. Entre línea y línea se permite un comodín ("*") que absorbe lo cantado que no está en
la letra (gritos, "oh oh", repeticiones no escritas).

También sirve a mitad de la separación: con `partial=True` la letra puede quedar "por la mitad" y se devuelven solo
las líneas que ya se oyeron enteras.
"""
from __future__ import annotations

import unicodedata
from pathlib import Path
from typing import Any

import numpy as np

SR = 16000
HOP = 320  # muestras por cuadro
VOCAB = {"<blank>": 0, "<pad>": 1, "</s>": 2, "<unk>": 3, "a": 4, "i": 5, "e": 6, "n": 7, "o": 8, "u": 9, "t": 10,
         "s": 11, "r": 12, "m": 13, "k": 14, "l": 15, "d": 16, "g": 17, "h": 18, "y": 19, "b": 20, "p": 21, "w": 22,
         "c": 23, "v": 24, "j": 25, "z": 26, "f": 27, "'": 28, "q": 29, "x": 30}
STAR = len(VOCAB)


def romanize(word: str) -> str:
    """'Corazón' -> 'corazon', 'Ñandú' -> 'nandu'. Deja solo letras a-z y apóstrofo (lo que conoce el modelo)."""
    s = unicodedata.normalize("NFKD", word.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.replace("’", "'")
    return "".join(c for c in s if ("a" <= c <= "z") or c == "'")


def emissions(audio: np.ndarray, models_dir: Path, device: str = "auto", chunk_s: float = 20.0,
              ctx_s: float = 1.0) -> np.ndarray:
    """Log-probabilidades por cuadro de 20 ms (T x V+1). La última columna es el comodín."""
    import torch

    from .ia import pesos

    dev = pesos.device(device)
    model = pesos.load(models_dir, "letra", dev)
    dtype = next(model.parameters()).dtype
    chunk, ctx = int(chunk_s * SR), int(ctx_s * SR)
    outs = []
    with torch.inference_mode():
        for start in range(0, len(audio), chunk):
            a0, a1 = max(0, start - ctx), min(len(audio), start + chunk + ctx)
            n = (min(start + chunk, len(audio)) - start) // HOP
            if n < 1 or a1 - a0 < SR // 2:
                continue
            x = torch.from_numpy(audio[a0:a1]).to(dev)[None]
            x = ((x - x.mean()) / (x.std() + 1e-6)).to(dtype)
            logits = model(x)[0].float()
            f0 = (start - a0) // HOP
            outs.append(logits[f0:f0 + n])
        if not outs:
            raise ValueError("audio demasiado corto para alinear")
        logits = torch.cat(outs)
        star = torch.zeros((logits.shape[0], 1), device=logits.device)  # comodín: gana solo si nada es claro
        return torch.log_softmax(torch.cat([logits, star], 1), dim=1).cpu().numpy()


def viterbi(em: np.ndarray, tokens: list[int], blank: int = 0, free_end: set[int] | None = None
            ) -> list[tuple[int, int]]:
    """Camino CTC más probable: (primer cuadro, último cuadro) de cada token, o (-1, -1) si no llegó a sonar.

    free_end: tokens en los que se permite terminar (para cuando el audio todavía no está completo)."""
    T = em.shape[0]
    ext = np.full(2 * len(tokens) + 1, blank, dtype=np.int64)
    ext[1::2] = tokens
    S = len(ext)
    if T < len(tokens) and not free_end:
        raise ValueError("audio demasiado corto para la letra")
    neg = -1e30
    alpha = np.full(S, neg)
    alpha[0] = em[0, ext[0]]
    alpha[1] = em[0, ext[1]]
    can_skip = np.zeros(S, dtype=bool)
    can_skip[2:] = (ext[2:] != blank) & (ext[2:] != ext[:-2])
    back = np.zeros((T, S), dtype=np.int8)
    step, skip = np.full(S, neg), np.full(S, neg)
    for t in range(1, T):
        step[1:] = alpha[:-1]
        skip[2:] = np.where(can_skip[2:], alpha[:-2], neg)
        best = np.maximum(np.maximum(alpha, step), skip)
        back[t] = np.where(best == alpha, 0, np.where(best == step, 1, 2))
        alpha = best + em[t, ext]
    if free_end:
        ends = [2 * k + 1 for k in free_end] + [2 * k + 2 for k in free_end]
        s = max(ends, key=lambda i: alpha[i])
    else:
        s = S - 1 if alpha[S - 1] >= alpha[S - 2] else S - 2
    first = [-1] * len(tokens)
    last = [-1] * len(tokens)
    for t in range(T - 1, -1, -1):
        if s % 2 == 1:
            k = s // 2
            first[k] = t
            if last[k] < 0:
                last[k] = t
        s -= int(back[t, s])
        if s < 0:
            break
    return list(zip(first, last))


def align_words(voice: np.ndarray, lines: list[str], models_dir: Path, device: str = "auto", partial: bool = False,
                em: np.ndarray | None = None) -> list[list[dict[str, Any]]]:
    """Para cada línea, sus palabras con inicio y fin (voice: mono a 16 kHz). Las palabras sin letras a-z, y las que
    todavía no sonaron, quedan sin tiempo."""
    em = emissions(voice, models_dir, device) if em is None else em
    tokens: list[int] = [STAR]
    spans: list[list[tuple[str, int, int]]] = []  # por línea: (palabra, primer token, último token)
    ends = {0}
    for text in lines:
        line_spans = []
        for w in text.split():
            r = romanize(w)
            if not r:
                line_spans.append((w, -1, -1))
                continue
            i0 = len(tokens)
            tokens += [VOCAB[c] for c in r]
            line_spans.append((w, i0, len(tokens) - 1))
        spans.append(line_spans)
        tokens.append(STAR)
        ends.add(len(tokens) - 1)
    path = viterbi(em, tokens, VOCAB["<blank>"], ends if partial else None)
    frame = HOP / SR
    out = []
    for line_spans in spans:
        words = []
        for w, i0, i1 in line_spans:
            if i0 < 0 or path[i0][0] < 0 or path[i1][1] < 0:
                words.append({"w": w})
                continue
            s, e = path[i0][0] * frame, (path[i1][1] + 1) * frame
            # confianza: probabilidad media de los cuadros donde suenan sus letras
            conf = float(np.mean([em[path[k][0], tokens[k]] for k in range(i0, i1 + 1)]))
            words.append({"w": w, "start": round(s, 3), "end": round(e, 3), "conf": round(conf, 2)})
        out.append(words)
    return out


def confidence(words: list[list[dict[str, Any]]]) -> float:
    """Qué tan segura quedó la alineación (mediana de las palabras de 3 letras o más; 0 = perfecta)."""
    every = [w for ln in words for w in ln if "conf" in w]
    v = [w["conf"] for w in every if len(romanize(w["w"])) >= 3]
    if len(v) < 8:  # letra cortita: se mira con lo que haya (antes daba "perfecta" sin mirar nada)
        v = [w["conf"] for w in every]
    return float(np.median(v)) if v else -9.0
