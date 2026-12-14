"""El alineador de letras de Meta (MMS, wav2vec2 + CTC), solo para leer: audio a 16 kHz -> letras cada 20 ms.

Misma red que transformers.Wav2Vec2ForCTC con "stable layer norm"; los nombres de las piezas son los del archivo.
"""
from __future__ import annotations

import torch
import torch.nn.functional as F
from torch import nn

DIM, HEADS, LAYERS, FF = 1024, 16, 24, 4096
CONV = [(1, 10, 5), (512, 3, 2), (512, 3, 2), (512, 3, 2), (512, 3, 2), (512, 2, 2), (512, 2, 2)]


class ConvLayer(nn.Module):
    def __init__(self, cin: int, k: int, s: int):
        super().__init__()
        self.conv = nn.Conv1d(cin, 512, k, s)
        self.layer_norm = nn.LayerNorm(512)

    def forward(self, x):
        return F.gelu(self.layer_norm(self.conv(x).transpose(1, 2)).transpose(1, 2))


class SelfAttention(nn.Module):
    def __init__(self):
        super().__init__()
        for n in ("q_proj", "k_proj", "v_proj", "out_proj"):
            setattr(self, n, nn.Linear(DIM, DIM))

    def forward(self, x):
        b, n, _ = x.shape
        q, k, v = (f(x).view(b, n, HEADS, -1).transpose(1, 2) for f in (self.q_proj, self.k_proj, self.v_proj))
        return self.out_proj(F.scaled_dot_product_attention(q, k, v).transpose(1, 2).reshape(b, n, DIM))


class FF_(nn.Module):
    def __init__(self):
        super().__init__()
        self.intermediate_dense, self.output_dense = nn.Linear(DIM, FF), nn.Linear(FF, DIM)

    def forward(self, x):
        return self.output_dense(F.gelu(self.intermediate_dense(x)))


class Layer(nn.Module):
    def __init__(self):
        super().__init__()
        self.attention, self.feed_forward = SelfAttention(), FF_()
        self.layer_norm, self.final_layer_norm = nn.LayerNorm(DIM), nn.LayerNorm(DIM)

    def forward(self, x):
        x = x + self.attention(self.layer_norm(x))
        return x + self.feed_forward(self.final_layer_norm(x))


class Aligner(nn.Module):
    def __init__(self, vocab: int = 31):
        super().__init__()
        self.conv_layers = nn.ModuleList([ConvLayer(*c) for c in CONV])
        self.fp_norm, self.fp_proj = nn.LayerNorm(512), nn.Linear(512, DIM)
        self.pos = nn.Conv1d(DIM, DIM, 128, padding=64, groups=16)
        self.layers = nn.ModuleList([Layer() for _ in range(LAYERS)])
        self.norm = nn.LayerNorm(DIM)
        self.lm_head = nn.Linear(DIM, vocab)

    def forward(self, x):
        x = x[:, None]
        for c in self.conv_layers:
            x = c(x)
        x = self.fp_proj(self.fp_norm(x.transpose(1, 2)))
        x = x + F.gelu(self.pos(x.transpose(1, 2))[..., :-1]).transpose(1, 2)
        for layer in self.layers:
            x = layer(x)
        return self.lm_head(self.norm(x))


def convert(sd: dict[str, torch.Tensor]) -> dict[str, torch.Tensor]:
    """Pasa los nombres del archivo de Hugging Face a los de acá (y junta la normalización de pesos)."""
    out = {}
    g = v = None
    for k, t in sd.items():
        if k.endswith(("pos_conv_embed.conv.weight_g", "pos_conv_embed.conv.parametrizations.weight.original0")):
            g = t
        elif k.endswith(("pos_conv_embed.conv.weight_v", "pos_conv_embed.conv.parametrizations.weight.original1")):
            v = t
        elif "masked_spec_embed" in k:
            continue
        else:
            k = k.removeprefix("wav2vec2.")
            for a, b in (("feature_extractor.", ""), ("feature_projection.layer_norm", "fp_norm"),
                         ("feature_projection.projection", "fp_proj"), ("encoder.pos_conv_embed.conv", "pos"),
                         ("encoder.layers", "layers"), ("encoder.layer_norm", "norm")):
                if k.startswith(a):
                    k = b + k[len(a):]
                    break
            out[k] = t
    # weight_norm con dim=2: una norma por posición del filtro
    out["pos.weight"] = g * v / v.norm(dim=(0, 1), keepdim=True)
    return out
