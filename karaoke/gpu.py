"""Memoria de la placa de video: siempre queda un margen libre (4 GB en una de 12, menos en las más chicas) para otros programas y por las dudas.

Antes de usar un modelo se mira cuánta memoria libre tiene la placa (contando la de los demás programas). Si no alcanza
para el modelo y su trabajo sin tocar el margen, se sacan de la placa los modelos que el tema actual no está usando
(Whisper primero, que es el más grande). Si igual no alcanza (otro programa la está ocupando), se espera a que se libere.
Además PyTorch tiene un techo: nunca toma más que lo total menos el margen.

Medido en la RTX 3060 (12 GB): pesos + trabajo de cada modelo, en GB, con un poco de holgura."""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable

log = logging.getLogger("karaoke.gpu")
GB = 1024 ** 3
# nombre: (pesos, trabajo mientras corre)
NEED: dict[str, tuple[float, float]] = {
    "voz": (0.35, 2.2), "coros": (0.25, 1.8), "banda": (0.35, 1.8), "letra": (1.25, 0.8), "whisper": (1.7, 0.8)}
ORDER = ["whisper", "coros", "banda", "letra", "voz"]  # qué se saca primero


def fair_reserve(total_gb: float, asked: float) -> float:
    """Cuánto se deja libre: con 4 GB fijos, una placa de 6 no tenía nunca lugar para separar la voz (hacen falta 2,6)."""
    return min(asked, max(0.6, 0.6 + (total_gb - 4) * 0.43))


class NoRoom(RuntimeError):
    """La placa no tiene memoria libre suficiente (la está usando otro programa)."""

    never = False  # True: ni vacía le alcanzaría, no tiene sentido esperar


class Gpu:
    def __init__(self, reserve_gb: float = 4.0):
        self.reserve = self.asked = reserve_gb
        self.exact = False  # el margen lo eligió el usuario
        self.lock = threading.RLock()
        self.pinned: set[str] = set()  # el que se está usando ahora: no se saca
        self.streaming = False  # separando la voz: la letra se alinea a la par, así que "voz" tampoco se saca
        self.on: bool | None = None
        self.total = float("inf")  # GB que tiene la placa
        self.unloaders: dict[str, Callable[[], None]] = {}
        self.loaded: Callable[[], set[str]] = lambda: set()

    def configure(self, asked: float, exact: bool) -> None:
        """Cuánta memoria se deja libre. exact: la que eligió el usuario, tal cual (nunca más del 60 % de la placa)."""
        if (asked, exact) != (self.asked, self.exact):
            self.asked, self.exact, self.on = asked, exact, None

    def available(self) -> bool:
        if self.on is None:
            try:
                import torch

                self.on = torch.cuda.is_available()
                if self.on:
                    total = torch.cuda.mem_get_info()[1]
                    self.total = total / GB
                    self.reserve = (min(self.asked, total / GB * 0.6) if self.exact else fair_reserve(total / GB, self.asked))
                    frac = max(0.2, min(1.0, (total - self.reserve * GB) / total))
                    torch.cuda.set_per_process_memory_fraction(frac)  # techo para PyTorch: el margen no se toca
                    log.info("Placa de %.1f GB: se dejan %.1f GB libres siempre", total / GB, self.reserve)
            except Exception:  # noqa: BLE001
                self.on = False
        return self.on

    @staticmethod
    def free_gb() -> float:
        import torch

        return torch.cuda.mem_get_info()[0] / GB

    def job(self) -> None:
        """Empieza otro trabajo: los modelos del anterior se pueden sacar si hace falta lugar."""
        with self.lock:
            self.pinned = set()

    def _release(self, keep: set[str]) -> bool:
        """Saca de la placa un modelo que no se esté usando. False si no queda ninguno para sacar."""
        have = self.loaded()
        for name in ORDER:
            if name in have and name not in keep and name in self.unloaders:
                log.info("Se saca %s de la placa para hacer lugar", name)
                self.unloaders[name]()
                self._empty()
                return True
        return False

    @staticmethod
    def _empty() -> None:
        import gc

        import torch

        gc.collect()
        torch.cuda.empty_cache()

    def ensure(self, name: str, wait: float = 120, say: Callable[[str], None] | None = None) -> bool:
        """Antes de usar `name`: que haya lugar para él sin tocar el margen. wait=0: si no hay, devuelve False (para
        precargar sin molestar). Si espera y no se libera, NoRoom."""
        if not self.available():
            return True
        w, a = NEED.get(name, (1.0, 1.0))
        t0 = time.time()
        told = False
        while True:
            with self.lock:
                if wait:
                    # solo se protege lo que se usa ahora (antes quedaba protegido todo lo del tema y no entraba
                    # el modelo siguiente: separar los coros esperaba al de la batería que ya había terminado)
                    self.pinned = {name} | ({"voz"} if self.streaming else set())
                need = self.reserve + a + (0 if name in self.loaded() else w)
                if self.free_gb() >= need:
                    return True
                if wait:
                    self._empty()  # PyTorch guarda memoria que ya no usa: se devuelve antes de sacar modelos
                    if self.free_gb() >= need:
                        return True
                while wait and self._release(self.pinned | {name}):  # precargar nunca saca otro modelo
                    if self.free_gb() >= need:
                        return True
                if not wait:
                    return False
            if time.time() - t0 > wait:
                e = NoRoom(f"La placa de video no tiene {need - self.reserve:.1f} GB libres (otro programa la "
                           "está usando). Cerrá juegos o Blender y se reintenta solo.")
                e.never = self.reserve + a + w > self.total
                raise e
            if not told:
                told = True
                log.info("Esperando %.1f GB libres en la placa para %s (hay %.1f)", need, name, self.free_gb())
                if say:
                    say("Esperando que se libere la placa de video")
            time.sleep(3)


gpu = Gpu()
