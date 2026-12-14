"""BS-RoFormer (voz) y MelBand RoFormer (coros), solo para separar (sin entrenamiento).

Misma red y mismos pesos que las versiones de lucidrains / ZFTurbo que trae audio-separator.
"""
from __future__ import annotations

from typing import Callable

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn
from torch.nn.attention import SDPBackend, sdpa_kernel

N_FFT, HOP, SR = 2048, 441, 44100
CHUNK = 352800  # 8 s
BS_BANDS = (2,) * 24 + (4,) * 12 + (12,) * 8 + (24,) * 8 + (48,) * 8 + (128, 129)
BACKENDS = [SDPBackend.FLASH_ATTENTION, SDPBackend.EFFICIENT_ATTENTION, SDPBackend.MATH]


class RMSNorm(nn.Module):
    def __init__(self, dim: int):
        super().__init__()
        self.scale = dim ** 0.5
        self.gamma = nn.Parameter(torch.ones(dim))

    def forward(self, x):
        # en 32 bits: con señales muy chicas o muy grandes, en 16 la norma se desborda
        y = x.float()
        n = torch.linalg.vector_norm(y, dim=-1, keepdim=True).clamp_min(1e-12)
        return (y * (self.scale / n)).to(x.dtype) * self.gamma


class Attention(nn.Module):
    def __init__(self, dim: int, heads: int, dim_head: int):
        super().__init__()
        self.heads, self.dim_head = heads, dim_head
        self.norm = RMSNorm(dim)
        self.to_qkv = nn.Linear(dim, heads * dim_head * 3, bias=False)
        self.to_gates = nn.Linear(dim, heads)
        self.to_out = nn.Sequential(nn.Linear(heads * dim_head, dim, bias=False), nn.Identity())

    def forward(self, x, rot):
        x = self.norm(x)
        b, n, _ = x.shape
        q, k, v = self.to_qkv(x).view(b, n, 3, self.heads, self.dim_head).permute(2, 0, 3, 1, 4).unbind(0)
        q, k = rotate(q, rot), rotate(k, rot)
        out = F.scaled_dot_product_attention(q, k, v)
        out = out * self.to_gates(x).sigmoid().transpose(1, 2).unsqueeze(-1)
        return self.to_out(out.transpose(1, 2).reshape(b, n, -1))


def rotate(t, rot):
    cos, sin = rot
    half = torch.stack((-t[..., 1::2], t[..., ::2]), dim=-1).flatten(-2)
    return t * cos + half * sin


class FeedForward(nn.Module):
    def __init__(self, dim: int, mult: int = 4):
        super().__init__()
        self.net = nn.Sequential(RMSNorm(dim), nn.Linear(dim, dim * mult), nn.GELU(), nn.Identity(),
                                 nn.Linear(dim * mult, dim), nn.Identity())

    def forward(self, x):
        return self.net(x)


class Transformer(nn.Module):
    def __init__(self, dim: int, heads: int, dim_head: int, norm_output: bool):
        super().__init__()
        self.layers = nn.ModuleList([nn.ModuleList([Attention(dim, heads, dim_head), FeedForward(dim)])])
        self.norm = RMSNorm(dim) if norm_output else nn.Identity()

    def forward(self, x, rot):
        for attn, ff in self.layers:
            x = attn(x, rot) + x
            x = ff(x) + x
        return self.norm(x)


class BandSplit(nn.Module):
    def __init__(self, dim: int, dims: tuple[int, ...]):
        super().__init__()
        self.dims = dims
        self.to_features = nn.ModuleList([nn.Sequential(RMSNorm(d), nn.Linear(d, dim)) for d in dims])

    def forward(self, x):
        return torch.stack([f(s) for s, f in zip(x.split(self.dims, dim=-1), self.to_features)], dim=-2)


class MaskEstimator(nn.Module):
    def __init__(self, dim: int, dims: tuple[int, ...], hidden_layers: int):
        super().__init__()
        self.to_freqs = nn.ModuleList()
        for d in dims:
            sizes = [dim, *([dim * 4] * hidden_layers), d * 2]
            net: list[nn.Module] = []
            for i, (a, b) in enumerate(zip(sizes[:-1], sizes[1:])):
                net.append(nn.Linear(a, b))
                if i < len(sizes) - 2:
                    net.append(nn.Tanh())
            self.to_freqs.append(nn.Sequential(nn.Sequential(*net), nn.GLU(dim=-1)))

    def forward(self, x):
        return torch.cat([f(b) for b, f in zip(x.unbind(dim=-2), self.to_freqs)], dim=-1)


class RoFormer(nn.Module):
    """kind: "bs" (bandas fijas) o "mel" (60 bandas mel que se superponen)."""

    def __init__(self, kind: str):
        super().__init__()
        self.kind = kind
        dim, depth, heads, dim_head = (512, 12, 8, 64) if kind == "bs" else (384, 6, 8, 64)
        if kind == "bs":
            dims = tuple(4 * f for f in BS_BANDS)
            self.final_norm = RMSNorm(dim)
        else:
            per_band = mel_bands() > 0
            idx = torch.arange(N_FFT // 2 + 1).repeat(per_band.shape[0], 1)[per_band]
            self.register_buffer("freq_indices", (idx[:, None] * 2 + torch.arange(2)).flatten(), persistent=False)
            self.register_buffer("bands_per_freq", per_band.sum(0).repeat_interleave(2).float(), persistent=False)
            dims = tuple(4 * int(n) for n in per_band.sum(1))
        self.layers = nn.ModuleList([nn.ModuleList([Transformer(dim, heads, dim_head, kind == "mel") for _ in range(2)])
                                     for _ in range(depth)])
        self.band_split = BandSplit(dim, dims)
        self.mask_estimators = nn.ModuleList([MaskEstimator(dim, dims, 1 if kind == "bs" else 2)])
        self.register_buffer("window", torch.hann_window(N_FFT), persistent=False)
        self.dim_head = dim_head
        self._rot: dict[int, tuple] = {}

    def rot(self, n: int, dtype, device):
        if n not in self._rot or self._rot[n][0].device != device or self._rot[n][0].dtype != dtype:
            freqs = 1.0 / (10000 ** (torch.arange(0, self.dim_head, 2, device=device).float() / self.dim_head))
            ang = torch.outer(torch.arange(n, device=device).float(), freqs).repeat_interleave(2, dim=-1)
            self._rot[n] = (ang.cos().to(dtype), ang.sin().to(dtype))
        return self._rot[n]

    def forward(self, audio):
        """audio: (lote, 2, muestras) en 32 bits -> la pista que busca el modelo, igual de larga."""
        b, ch, n = audio.shape
        dtype = self.band_split.to_features[0][1].weight.dtype
        spec = torch.stft(audio.reshape(b * ch, n), N_FFT, HOP, window=self.window, return_complex=True)
        f, t = spec.shape[-2:]
        spec = spec.view(b, ch, f, t).transpose(1, 2).reshape(b, f * ch, t)  # izquierda y derecha intercaladas
        x = torch.view_as_real(spec if self.kind == "bs" else spec[:, self.freq_indices])
        x = self.band_split(x.permute(0, 2, 1, 3).flatten(2).to(dtype))  # b t bandas dim
        _, t, bands, d = x.shape
        rt, rf = self.rot(t, dtype, x.device), self.rot(bands, dtype, x.device)
        with sdpa_kernel(BACKENDS):
            for time_tr, freq_tr in self.layers:
                x = x.transpose(1, 2).reshape(b * bands, t, d)
                x = time_tr(x, rt)
                x = x.view(b, bands, t, d).transpose(1, 2).reshape(b * t, bands, d)
                x = freq_tr(x, rf).view(b, t, bands, d)
        if self.kind == "bs":
            x = self.final_norm(x)
        mask = self.mask_estimators[0](x).float()
        mask = torch.view_as_complex(mask.view(b, t, -1, 2).transpose(1, 2).contiguous())
        if self.kind == "mel":
            full = torch.zeros_like(spec).index_add_(1, self.freq_indices, mask)
            mask = full / self.bands_per_freq[None, :, None].clamp(min=1e-8)
        spec = (spec * mask).view(b, f, ch, t).transpose(1, 2).reshape(b * ch, f, t)
        return torch.istft(spec, N_FFT, HOP, window=self.window, length=n).view(b, ch, n)


def mel_bands(n_mels: int = 60) -> torch.Tensor:
    """El mismo banco de filtros mel que librosa (escala de Slaney)."""
    def to_mel(f):
        f = np.asarray(f, dtype=float)
        return np.where(f >= 1000, 15 + np.log(np.maximum(f, 1e-9) / 1000) / (np.log(6.4) / 27), f * 3 / 200)

    def to_hz(m):
        return np.where(m >= 15, 1000 * np.exp((np.log(6.4) / 27) * (m - 15)), m * 200 / 3)

    freqs = np.fft.rfftfreq(N_FFT, 1 / SR)
    pts = to_hz(np.linspace(to_mel(0.0), to_mel(SR / 2), n_mels + 2))
    d = np.diff(pts)
    ramps = pts[:, None] - freqs[None]
    w = np.maximum(0, np.minimum(-ramps[:-2] / d[:-1, None], ramps[2:] / d[1:, None])).astype(np.float32)
    w[0, 0] = 1.0
    w[-1, -1] = 1.0
    return torch.from_numpy(w)


@torch.inference_mode()
def extract(model: RoFormer, mix: np.ndarray, overlap: int = 2, batch: int = 1,
            progress: Callable[[float], None] | None = None) -> np.ndarray:
    """Pasa el tema por ventanas de 8 s superpuestas. mix: (2, muestras) float32."""
    dev = next(model.parameters()).device
    n = mix.shape[1]
    x = torch.from_numpy(mix).to(dev)
    if n < CHUNK:
        x = F.pad(x, (0, CHUNK - n))
    total = x.shape[1]
    step = CHUNK // overlap
    starts = list(range(0, total - CHUNK + 1, step))
    if starts[-1] != total - CHUNK:
        starts.append(total - CHUNK)
    win = torch.hamming_window(CHUNK, periodic=False, device=dev)
    out, cnt = torch.zeros_like(x), torch.zeros(total, device=dev)
    for i in range(0, len(starts), batch):
        grp = starts[i:i + batch]
        y = model(torch.stack([x[:, s:s + CHUNK] for s in grp]))
        for s, yy in zip(grp, y):
            out[:, s:s + CHUNK] += yy * win
            cnt[s:s + CHUNK] += win
        if progress:
            progress(min(1.0, (i + len(grp)) / len(starts)))
    return (out / cnt.clamp(min=1e-10))[:, :n].cpu().numpy()
