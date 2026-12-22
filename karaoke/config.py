"""Configuración: rutas, puerto y opciones. Se puede cambiar con variables de entorno o con config.json."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def home() -> Path:
    """Dónde van los temas y los modelos. Instalado en Archivos de programa (archivo "instalado" al lado) no se puede
    escribir ahí: van a la carpeta del usuario."""
    if (ROOT / "instalado").exists():
        if sys.platform == "darwin":  # la app va en Aplicaciones, que no se toca: lo del usuario va a su Biblioteca
            return Path.home() / "Library/Application Support/KaraokeH"
        base = os.environ.get("LOCALAPPDATA" if sys.platform == "win32" else "XDG_DATA_HOME") or Path.home() / ".local/share"
        return Path(base) / "KaraokeH"
    return ROOT


OUT = {"daw": "KaraokeH - Pistas", "mix": "KaraokeH - Mezclas", "pdf": "KaraokeH - Cifrados",
       "take": "KaraokeH - Grabaciones"}


def music() -> Path:
    """La carpeta Música del usuario (o la personal, si no hay). En Linux se llama según el idioma del sistema: lo dice
    ~/.config/user-dirs.dirs."""
    if sys.platform == "linux":
        cfg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "user-dirs.dirs"
        try:
            m = re.search(r'^\s*XDG_MUSIC_DIR="(.+)"', cfg.read_text(encoding="utf-8"), re.M)
        except (OSError, ValueError):
            m = None
        if m and (p := Path(m[1].replace("$HOME", str(Path.home()), 1))).is_dir():
            return p
    p = Path.home() / "Music"
    return p if p.exists() else Path.home()


def out_root(chosen: str = "") -> Path:
    """Dónde se guarda lo que el usuario exporta: la carpeta que eligió en Ajustes o, si no eligió, Música."""
    if chosen:
        p = Path(chosen)
        if not p.is_dir():
            raise RuntimeError(f"No está la carpeta {p}. Si es de un disco externo, enchufalo; si no, elegí otra en Ajustes → Archivos")
        return p
    return music()


@dataclass
class Settings:
    data_dir: Path = field(default_factory=lambda: home() / "library")
    models_dir: Path = field(default_factory=lambda: home() / "models")
    host: str = "0.0.0.0"
    port: int = 8765
    mic_port: int = 8767  # https, para usar los celulares como micrófono
    # "alta": RoFormer para la voz + HTDemucs para batería/bajo/otros (~65 s por tema en una RTX 3060).
    # "rapida": solo HTDemucs (~15 s, se escucha más voz residual).
    separation: str = "alta"
    vocal_model: str = "model_bs_roformer_ep_317_sdr_12.9755.ckpt"
    stems_model: str = "htdemucs.yaml"
    backing_model: str = "mel_band_roformer_karaoke_aufr33_viperx_sdr_10.1956.ckpt"
    whisper_model: str = "large-v3"  # reconoce mejor el canto que turbo (medido)
    ai_voice: str = "voz"  # qué red hace cada cosa (ver karaoke/ia/pesos.py)
    ai_backing: str = "coros"
    ai_band: str = "banda"
    ai_passes: int = 2  # cuántas veces se pasa cada pedazo
    max_height: int = 1080
    device: str = "auto"  # auto | cuda | mps (Mac) | cpu
    vram_reserve_gb: float = 4.0  # memoria de la placa que siempre queda libre (otros programas, por las dudas)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "karaoke.db"

    def song_dir(self, song_id: int) -> Path:
        return self.data_dir / "songs" / f"{song_id:05d}"

    def ensure_dirs(self) -> None:
        (self.data_dir / "songs").mkdir(parents=True, exist_ok=True)
        self.models_dir.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    s = Settings()
    cfg = home() / "config.json"
    if cfg.exists():
        for k, v in json.loads(cfg.read_text(encoding="utf-8")).items():
            if hasattr(s, k):
                setattr(s, k, Path(v) if k.endswith("_dir") else v)
    for k in asdict(s):
        env = os.environ.get(f"KARAOKE_{k.upper()}")
        if env is not None:
            cur = getattr(s, k)
            setattr(s, k, Path(env) if isinstance(cur, Path) else type(cur)(env))
    return s


# Las carpetas de un archivo, con el nombre del usuario adentro: los errores los ven también los celulares. Los enlaces no.
FOLDERS = re.compile(r"""(?:(?<![A-Za-z])[A-Za-z]:[\\/]+|(?<![\w:/.])/(?=\S)|[^\s\\/:'"]+\\+)(?:[^\\/:*?"<>|\n]+[\\/]+)+""")


def no_folders(text: str) -> str:
    return FOLDERS.sub("", text)


def last_words(err: str | bytes, n: int = 200) -> str:
    """El final de lo que dijo ffmpeg. Las carpetas se sacan antes de cortar: media ruta ya no se reconoce como ruta."""
    return no_folders(err.decode("utf-8", "replace") if isinstance(err, bytes) else err).strip()[-n:]


def ffmpeg_exe() -> str:
    """ffmpeg del sistema o, si no hay, el que trae imageio-ffmpeg copiado como tools/ffmpeg(.exe) y puesto en
    el PATH (audio-separator y pydub lo buscan por nombre)."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    tools = home() / "tools"
    dst = tools / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    if not dst.exists():  # (imageio lo ejecuta para probarlo y con la PC muy cargada a veces dice que no está)
        import imageio_ffmpeg

        src = Path(imageio_ffmpeg.get_ffmpeg_exe())
        tools.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(dst.name + ".part")
        shutil.copy2(src, tmp)
        tmp.replace(dst)
    os.environ["PATH"] = str(tools) + os.pathsep + os.environ.get("PATH", "")
    return str(dst)


def cuda_available() -> bool:
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def prepare_cuda_dlls() -> None:
    """faster-whisper (CTranslate2) usa las librerías de CUDA que trae PyTorch: en Windows hay que decirle dónde están y
    en Linux, cargarlas antes (las pide por nombre, y si ya están en memoria usa esas)."""
    if sys.platform == "linux" and cuda_available():
        import ctypes

        for base in sys.path:
            for so in (*Path(base).glob("nvidia/cublas/lib/libcublas.so.*"), *Path(base).glob("nvidia/cudnn/lib/libcudnn.so.*")):
                try:
                    ctypes.CDLL(str(so), mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass  # si de verdad falta algo, load_whisper sigue con el procesador
    if sys.platform != "win32":
        return
    try:
        import torch

        lib = Path(torch.__file__).parent / "lib"
        if lib.exists():
            os.add_dll_directory(str(lib))
            os.environ["PATH"] = str(lib) + os.pathsep + os.environ.get("PATH", "")
    except Exception:
        pass


settings = load_settings()
