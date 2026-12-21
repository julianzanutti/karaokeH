"""Los pesos de cada red: se bajan una vez, se guardan compactos (16 bits) y se cargan en segundos.

El archivo original se baja a models/, se convierte a models/compactos/<nombre>.safetensors y se puede borrar.
"""
from __future__ import annotations

import gc
import hashlib
import json
import logging
import shutil
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from ..config import ROOT

log = logging.getLogger("karaoke.pesos")
INSTALLED = (ROOT / "instalado").exists()

UVR = "https://github.com/TRvlvr/model_repo/releases/download/all_public_uvr_models/"
SEP = "https://github.com/nomadkaraoke/python-audio-separator/releases/download/model-configs/"
MODELS: dict[str, dict[str, Any]] = {
    "voz": {"file": "model_bs_roformer_ep_317_sdr_12.9755.ckpt", "urls": [UVR, SEP], "label": "separador de voz"},
    "coros": {"file": "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt", "urls": [SEP, UVR],
              "label": "separador de coros"},
    "banda": {"file": "955717e8-8726e21a.th", "urls": ["https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/"],
              "sha": "8726e21a", "label": "separador de instrumentos"},
    "letra": {"file": "mms-aligner.safetensors", "label": "sincronizador de letra",
              "urls": ["https://huggingface.co/MahmoudAshraf/mms-300m-1130-forced-aligner/resolve/main/model.safetensors"]},
    # ---- los que se eligen en Ajustes → Avanzado. Misma red, otros pesos (se comprobó pieza por pieza que encajan)
    "voz_limpia": {"file": "mel_band_roformer_kim_ft2_bleedless_unwa.ckpt", "urls": [SEP], "net": "mel", "mb": 913,
                   "label": "separador de voz (Kim bleedless)"},
    "voz_llena": {"file": "bs_roformer_vocals_revive_v3e_unwa.ckpt", "urls": [SEP], "net": "bs", "mb": 639,
                  "sha": "1b0751b9a15c591407c3b77f08eb4ad3005e42e96051f3f2b39760f1130c467b",
                  "label": "separador de voz (Revive v3e)"},
    "voz_agil": {"file": "vocals_mel_band_roformer.ckpt", "urls": [SEP], "net": "mel", "mb": 913,
                 "label": "separador de voz (Kim Mel-RoFormer)"},
    "coros_gabox": {"file": "mel_band_roformer_karaoke_gabox_v2.ckpt", "urls": [SEP], "net": "mel", "mb": 913,
                    "sha": "ec34be50327aeaf1a996c27977f5c30d1ac80c0076d69683d3e5184c31ea29d3",
                    "label": "separador de coros (Gabox v2)"},
    "banda_ft": {"parts": ["ft_bateria", "ft_bajo", "ft_resto", "ft_voz"], "mb": 336, "need": (1.2, 1.8),
                 "label": "separador de instrumentos (HTDemucs afinado)"},
    **{n: {"file": f, "urls": ["https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/"], "sha": f[9:17],
           "label": "separador de instrumentos (HTDemucs afinado)", "inner": True}
       for n, f in {"ft_bateria": "f7e0c4bc-ba3fe64a.th", "ft_bajo": "d12395a8-e57c48e6.th",
                    "ft_resto": "92cfc3b6-ef3bcb9c.th", "ft_voz": "04573f0d-f3cf25b2.th"}.items()},
}
MODELS["voz"].update(net="bs", mb=639)
MODELS["coros"].update(net="mel", mb=913)
MODELS["banda"]["mb"], MODELS["letra"]["mb"] = 84, 1262
_loaded: dict[str, Any] = {}
_which: dict[str, tuple[str, str]] = {}  # con qué modelo y en qué placa está cargado cada papel
_base: dict[str, tuple[float, float]] = {}
_lock = threading.RLock()


def device(pref: str = "auto") -> str:
    import torch

    if pref == "cpu":
        return "cpu"
    if torch.cuda.is_available():
        return "cuda"
    if sys.platform == "darwin" and torch.backends.mps.is_available():  # Mac con chip de Apple
        return "mps"
    return "cpu"


def whole(path: Path) -> bool:
    """¿El .safetensors está entero? Un corte de luz o un disco lleno dejan uno trunco, que antes fallaba para siempre.
    Se compara el largo con lo que dice su propio encabezado (instantáneo: no se leen los pesos)."""
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            n = int.from_bytes(f.read(8), "little")
            if not 2 <= n <= min(size, 100_000_000):
                return False
            head = json.loads(f.read(n))
        return max(v["data_offsets"][1] for k, v in head.items() if k != "__metadata__") + 8 + n == size
    except (OSError, ValueError, KeyError, TypeError):
        return False


def ready(models_dir: Path, name: str) -> bool:
    return all(whole(models_dir / "compactos" / f"{n}.safetensors") for n in MODELS[name].get("parts", [name]))


def catalog(models_dir: Path, used: set[str]) -> list[dict[str, Any]]:
    out = []
    for n, m in MODELS.items():
        if not m.get("inner"):
            files = [models_dir / "compactos" / f"{x}.safetensors" for x in m.get("parts", [n])]
            here = ready(models_dir, n)
            out.append({"id": n, "label": m["label"], "ready": here, "used": n in used,
                        "mb": round(sum(f.stat().st_size for f in files) / 1e6) if here else m["mb"]})
    return out


def remove(models_dir: Path, name: str) -> None:
    """Borra un modelo bajado (se vuelve a bajar si se elige de nuevo)."""
    for n in MODELS[name].get("parts", [name]):
        for f in (models_dir / "compactos" / f"{n}.safetensors", models_dir / MODELS[n]["file"]):
            f.unlink(missing_ok=True)


def _download(models_dir: Path, name: str, say: Callable[[float], None] | None) -> Path:
    import httpx

    m = MODELS[name]
    dst = models_dir / m["file"]
    if dst.exists():
        return dst
    hf = Path.home() / ".cache/huggingface/hub/models--MahmoudAshraf--mms-300m-1130-forced-aligner/snapshots"
    if name == "letra" and (found := next(iter(hf.glob("*/model.safetensors")), None)):
        return found  # ya estaba bajado por la versión anterior
    tmp = dst.with_suffix(".part")
    err: Exception | None = None
    for base in m["urls"]:
        url = base if base.endswith(".safetensors") else base + m["file"]
        try:
            have = tmp.stat().st_size if tmp.exists() else 0  # una descarga cortada sigue desde donde quedó
            with httpx.stream("GET", url, follow_redirects=True, timeout=60,
                              headers={"Range": f"bytes={have}-"} if have else None) as r:
                if r.status_code == 416:
                    tmp.unlink()
                r.raise_for_status()
                got = have if r.status_code == 206 else 0
                size = int(r.headers.get("content-length") or 0)
                total = got + size if size else 0
                with open(tmp, "ab" if got else "wb") as f:
                    for chunk in r.iter_bytes(1 << 20):
                        f.write(chunk)
                        got += len(chunk)
                        if say and total:
                            say(got / total)
                if total and got != total:
                    raise RuntimeError("descarga cortada")
            tmp.replace(dst)
            if say:
                say(1.0)
            return dst
        except Exception as e:  # noqa: BLE001 - se prueba la otra dirección
            err = e
    raise RuntimeError(f"No se pudo bajar el {m['label']}: {err}")


def ensure(models_dir: Path, name: str, say: Callable[[float], None] | None = None) -> Path:
    """Deja listo el archivo compacto (lo baja y convierte si hace falta)."""
    if parts := MODELS[name].get("parts"):
        for k, n in enumerate(parts):
            ensure(models_dir, n, (lambda p, k=k: say((k + p) / len(parts))) if say else None)
        return models_dir / "compactos"
    out = models_dir / "compactos" / f"{name}.safetensors"
    if out.exists():
        if whole(out):
            return out
        log.warning("El modelo %s estaba dañado: se arma de nuevo", name)
        out.unlink()
    models_dir.mkdir(parents=True, exist_ok=True)
    src = _download(models_dir, name, say)
    import torch  # después de bajar: la primera vez tarda minutos en leerse de un disco mecánico
    from safetensors.torch import load_file, save_file

    log.info("Compactando %s", src.name)
    meta: dict[str, str] = {}
    if want := MODELS[name].get("sha"):
        with open(src, "rb") as f:
            good = hashlib.file_digest(f, "sha256").hexdigest().startswith(want)
        if not good:
            _damaged(src, models_dir, name)
    if src.suffix == ".th":
        sd, kwargs = _read_demucs(src)
        meta["kwargs"] = json.dumps(kwargs)
    elif name == "letra":
        from .wav2vec import convert

        if not whole(src):
            _damaged(src, models_dir, name)

        sd = convert(load_file(str(src)))
    else:
        try:
            sd = torch.load(src, map_location="cpu", weights_only=True, mmap=True)
        except (RuntimeError, EOFError, OSError) as e:
            if "memory" in str(e).lower():
                raise
            _damaged(src, models_dir, name)
        sd = {k: v for k, v in (sd.get("state_dict") or sd).items() if "rotary_embed" not in k}
    sd = {k: (v.half() if v.is_floating_point() else v).contiguous().clone() for k, v in sd.items()}
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    save_file(sd, str(tmp), metadata=meta or None)
    tmp.replace(out)
    del sd
    if INSTALLED and src.parent == models_dir:  # con el compacto alcanza: son 2 GB menos en el disco
        gc.collect()
        try:
            src.unlink()
        except OSError:
            log.warning("No se pudo borrar %s", src.name)
    return out


def _damaged(src: Path, models_dir: Path, name: str) -> None:
    """Lo que se bajó está roto: se borra (si es nuestro) y el próximo intento lo baja de nuevo."""
    if src.parent == models_dir:
        src.unlink(missing_ok=True)
    raise RuntimeError(f"El {MODELS[name]['label']} llegó dañado: se vuelve a bajar")


def _read_demucs(src: Path) -> tuple[dict, dict]:
    """El .th de Demucs guarda la clase con su nombre viejo (demucs.htdemucs): se le muestra la de acá."""
    import torch

    from . import demucs
    from .demucs import htdemucs

    names = {"demucs": demucs, "demucs.htdemucs": htdemucs}
    old = {k: sys.modules.get(k) for k in names}
    sys.modules.update(names)
    try:
        pk = torch.load(src, map_location="cpu", weights_only=False)  # archivo de Meta, con la huella verificada
    finally:
        for k, v in old.items():
            sys.modules.pop(k, None) if v is None else sys.modules.__setitem__(k, v)
    kw = {k: (float(v) if type(v).__name__ == "Fraction" else v) for k, v in pk["kwargs"].items()}
    return pk["state"], kw


def load(models_dir: Path, name: str, dev: str, say: Callable[[float], None] | None = None, variant: str = ""):
    """name = para qué es (voz, coros, banda, letra); variant = qué modelo lo hace. La red lista para usar (queda cargada hasta unload). Antes se hace lugar en la placa (ver karaoke/gpu.py)."""
    variant = variant or name
    if name in _loaded and _which.get(name) != (variant, dev):
        unload(name)  # se cambió en Ajustes
    if dev == "cuda":
        from ..gpu import NEED, gpu

        _base.setdefault(name, NEED.get(name, (1.0, 1.0)))
        NEED[name] = MODELS[variant].get("need", _base[name])
        gpu.ensure(name)
    with _lock:
        if name in _loaded:
            return _loaded[name]
        import torch
        from safetensors import safe_open
        from safetensors.torch import load_file

        path = ensure(models_dir, variant, say)
        files = [path / f"{n}.safetensors" for n in MODELS[variant]["parts"]] if path.is_dir() else [path]
        with _skip_init():
            if name in ("voz", "coros"):
                from .roformer import RoFormer

                net = RoFormer(MODELS[variant]["net"])
            elif name == "letra":
                from .wav2vec import Aligner

                net = Aligner()
            else:
                from fractions import Fraction

                from .demucs import Four, build

                nets = []
                for p in files:
                    with safe_open(str(p), "pt") as f:
                        kw = json.loads(f.metadata()["kwargs"])
                    if "segment" in kw:
                        kw["segment"] = Fraction(kw["segment"]).limit_denominator(100)
                    nets.append(build(kw))
                net = nets[0] if len(nets) == 1 else Four(nets)
        half = dev == "cuda" and name != "banda"  # Demucs mezcla precisiones por dentro: pesos en 32 y autocast
        net = net.half() if half else net.float()
        for part, p in zip([net] if len(files) == 1 else net.nets, files):
            part.load_state_dict(load_file(str(p)))
        _which[name] = (variant, dev)
        _loaded[name] = net.eval().requires_grad_(False).to(dev)
        return _loaded[name]


class _skip_init:
    """Crear la red sin gastar tiempo en números al azar que enseguida se pisan con los pesos."""

    def __enter__(self):
        import torch

        self.saved = {n: getattr(torch.nn.init, n) for n in ("kaiming_uniform_", "uniform_", "normal_", "trunc_normal_")}
        for n in self.saved:
            setattr(torch.nn.init, n, lambda t, *a, **k: t)

    def __exit__(self, *a):
        import torch

        for n, f in self.saved.items():
            setattr(torch.nn.init, n, f)


def loaded() -> list[str]:
    return list(_loaded)


def unload(*names: str) -> None:
    with _lock:
        for n in names or list(_loaded):
            _loaded.pop(n, None)
    torch = sys.modules.get("torch")
    if torch is not None:
        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        elif sys.platform == "darwin" and torch.backends.mps.is_available():
            torch.mps.empty_cache()


def free_space_ok(models_dir: Path, gb: float = 3) -> bool:
    return shutil.disk_usage(models_dir).free > gb * 2**30
