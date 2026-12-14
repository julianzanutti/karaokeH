"""Lo poco que las redes de Demucs usan de sus utilidades."""
from __future__ import annotations

import functools
import math

import torch
from torch.nn import functional as F


def capture_init(init):
    @functools.wraps(init)
    def __init__(self, *args, **kwargs):
        self._init_args_kwargs = (args, kwargs)
        init(self, *args, **kwargs)

    return __init__


def center_trim(x: torch.Tensor, ref):
    size = ref.size(-1) if isinstance(ref, torch.Tensor) else ref
    d = x.size(-1) - size
    return x[..., d // 2: x.size(-1) - (d - d // 2)] if d else x


def unfold(a, kernel_size, stride):
    *shape, length = a.shape
    n = math.ceil(length / stride)
    a = F.pad(a, (0, (n - 1) * stride + kernel_size - length)).contiguous()
    return a.as_strided([*shape, n, kernel_size], [*a.stride()[:-1], stride, 1])


def should_fallback_to_cpu_for_complex_ops(device) -> bool:
    return device.type not in ("cpu", "cuda")


def should_fallback_to_cpu_for_demucs_mask(device, cac) -> bool:
    return should_fallback_to_cpu_for_complex_ops(device)
