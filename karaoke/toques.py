"""Qué toca cada instrumento, para verlo venir en el ensayo: las notas del bajo y los golpes de la batería (toques.json).

    {"version": 1, "bass": [[desde, hasta, nota MIDI], ...], "drums": {"kick": [t, ...], "snare": [...], "hat": [...]}}

En segundos del audio y donde sonó de verdad: no se acomoda nada a la grilla. Sale de las pistas separadas, con los
mismos detectores que los MIDI de daw.py: sin modelos de IA y sin placa de video.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from . import daw, sonido

VERSION = 1
PARTS = {"kick": daw.GM_KICK, "snare": daw.GM_SNARE, "hat": daw.GM_HAT}


def silent(x: np.ndarray) -> bool:
    """Una pista que casi no suena es lo que se coló de los otros instrumentos: el tema no tiene ese instrumento."""
    n = 3 * sonido.SR
    e = [float(np.sqrt(np.mean(x[:, i:i + n] ** 2))) for i in range(0, x.shape[1], n)]
    return not e or np.percentile(e, 90) < 3e-3


def analyze(stems: Path) -> dict[str, Any]:
    """Lo que tocan el bajo y la batería (lo que falta o está en silencio queda vacío)."""
    def load(name: str) -> np.ndarray | None:
        p = stems / f"{name}.flac"
        x = sonido.read(p) if p.exists() else None
        return None if x is None or silent(x) else x

    bass: list[list[float]] = []
    if (x := load("bass")) is not None:
        bass = [[round(a, 3), round(b, 3), midi] for a, b, midi, _ in daw.bass_notes(x)]
    hits: dict[int, list[tuple[float, float]]] = {}
    if (x := load("drums")) is not None:
        hits = daw.drum_hits(x)
    hits[daw.GM_KICK] = [h for h in hits.get(daw.GM_KICK, []) if h[1] >= daw.WEAK_KICK]  # los flojos caen en cualquier lado
    return {"version": VERSION, "bass": bass,
            "drums": {k: [round(t, 3) for t, _ in hits.get(note, [])] for k, note in PARTS.items()}}
