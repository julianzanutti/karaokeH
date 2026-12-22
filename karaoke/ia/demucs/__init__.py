"""HTDemucs (batería / bajo / resto / voz): la red de Meta, con lo justo para separar."""
from __future__ import annotations

from typing import Callable

import numpy as np
import torch

SR = 44100
SOURCES = ("drums", "bass", "other", "vocals")


def build(kwargs: dict):
    from .htdemucs import HTDemucs

    return HTDemucs(**kwargs)


class Four(torch.nn.Module):
    """htdemucs_ft: cuatro redes, cada una afinada para una pista. De cada una se usa solo la suya."""

    def __init__(self, nets: list):
        super().__init__()
        self.nets = torch.nn.ModuleList(nets)
        self.samplerate, self.segment = nets[0].samplerate, nets[0].segment
        self.voice = True

    def forward(self, x):
        out = [net(x)[:, i] if i < 3 or self.voice else None for i, net in enumerate(self.nets)]
        return torch.stack([torch.zeros_like(out[0]) if y is None else y for y in out], 1)


@torch.inference_mode()
def split(model, mix: np.ndarray, shifts: int = 2, overlap: float = 0.25, batch: int = 2,
          progress: Callable[[float], None] | None = None) -> dict[str, np.ndarray]:
    """mix: (2, muestras). Igual que apply_model de Demucs: ventanas de 7,8 s con fundido triangular, promediando
    `shifts` pasadas corridas en el tiempo. A la placa va solo la ventana que se está separando: con el tema entero
    ahí (0,4 GB por minuto) los enganchados y los vivos largos se quedaban sin memoria."""
    dev = next(model.parameters()).device
    x = torch.from_numpy(mix)
    ref = x.mean(0)
    mu, sd = ref.mean(), ref.std().clamp_min(1e-8)
    x = (x - mu) / sd
    n = x.shape[1]
    seg, pad = int(model.samplerate * float(model.segment)), SR // 2
    x = torch.nn.functional.pad(x, (pad, pad + seg))
    stride = int((1 - overlap) * seg)
    tri = torch.cat([torch.arange(1, seg // 2 + 1), torch.arange(seg - seg // 2, 0, -1)]).float()
    tri /= tri.max()
    out = torch.zeros(4, 2, n)
    rng = np.random.default_rng(0)  # siempre los mismos corrimientos: el mismo tema da siempre el mismo resultado
    jobs = []
    for _ in range(shifts):
        off = int(rng.integers(0, pad))
        jobs.append((off, list(range(0, n + pad - off, stride))))
    total, done = sum(len(j[1]) for j in jobs), 0
    for off, starts in jobs:
        w = torch.zeros(n + pad - off + seg)  # cuánto pesa cada muestra entre las ventanas que la tocan
        for s in starts:
            w[s:s + seg] += tri
        cut = pad - off  # lo de antes es el relleno
        for i in range(0, len(starts), batch):
            grp = starts[i:i + batch]
            with torch.autocast(dev.type, torch.float16, enabled=dev.type == "cuda"):
                y = model(torch.stack([x[:, off + s: off + s + seg] for s in grp]).to(dev))
            for s, yy in zip(grp, y.float().cpu()):
                a, b = max(s, cut), min(s + seg, cut + n)
                if b > a:
                    out[..., a - cut:b - cut] += yy[..., a - s:b - s] * (tri[a - s:b - s] / w[a:b].clamp_min(1e-8))
            done += len(grp)
            if progress:
                progress(done / total)
    return dict(zip(SOURCES, out.mul_(sd / shifts).add_(mu).numpy()))
