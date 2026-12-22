"""Qué micrófonos hay y cuáles están abiertos. Un micrófono se abre solo mientras hace falta (al preparar un tema, al
cantar o al probarlo en Ajustes): el resto del tiempo la app no escucha nada.

Cada fuente tiene una clave: "dev:<id>:mix" (o L / R: los dos canales de un receptor de micrófonos inalámbricos son dos
personas), "phone:<m1>" (un celular) o "none" (sin micrófono).
"""
from __future__ import annotations

import sys
from typing import Any

from PySide6.QtCore import QObject, Signal

from .motor import Motor

# la nota se mide sobre los últimos 43 ms de voz: su "centro" quedó atrás lo que dice LAG
LAG = {"dev": 0.032, "phone": 0.045}


def parse(key: str) -> tuple[str, str, str]:
    kind, _, rest = (key or "none").partition(":")
    if kind == "phone":
        return "phone", rest, ""
    if kind == "dev":
        dev, _, ch = rest.rpartition(":")
        return "dev", dev, ch or "mix"
    return "none", "", ""


class Mics(QObject):
    changed = Signal()
    lost = Signal(str)  # se cortó el celular de alguien que está cantando (su nombre)

    def __init__(self, motor: Motor, parent: QObject | None = None):
        super().__init__(parent)
        self.m = motor
        self.devs: list[dict[str, Any]] = []
        self.outs: list[dict[str, Any]] = []
        self.phones: dict[str, dict[str, Any]] = {}
        self.voices: dict[str, int] = {}  # clave -> voz del motor
        self.wanted: set[str] = set()  # lo que pidió el escenario: un celular que se corta y vuelve se reabre solo
        self.error = ""
        self.phone_audio = True

    def refresh(self) -> None:
        self.devs = self.m.devices(True)
        self.outs = self.m.devices(False)
        self.changed.emit()

    def default(self) -> str:
        d = next((d for d in self.devs if d["default"]), self.devs[0] if self.devs else None)
        return f"dev:{d['id']}:mix" if d else "none"

    def sources(self) -> list[dict[str, Any]]:
        out = []
        for d in sorted(self.devs, key=lambda d: not d["default"]):
            out.append({"key": f"dev:{d['id']}:mix", "label": d["name"], "kind": "dev"})
            if d["channels"] == 2:
                out.append({"key": f"dev:{d['id']}:L", "label": f"{d['name']} · mic 1 (izq.)", "kind": "dev"})
                out.append({"key": f"dev:{d['id']}:R", "label": f"{d['name']} · mic 2 (der.)", "kind": "dev"})
        for p in self.phones.values():
            out.append({"key": f"phone:{p['id']}", "label": f"Celular de {p['name']}", "kind": "phone",
                        "player_id": p["player_id"]})
        out.append({"key": "none", "label": "Sin micrófono", "kind": "none"})
        return out

    def has(self, key: str) -> bool:
        return any(s["key"] == key for s in self.sources())

    def set_phones(self, mics: list[dict[str, Any]]) -> None:
        now = {m["id"]: m for m in mics}
        for pid in [p for p in self.phones if p not in now]:
            self._close(f"phone:{pid}")
            if f"phone:{pid}" in self.wanted:
                self.lost.emit(self.phones[pid]["name"])
        if now != self.phones:
            self.phones = now
            for k in self.wanted:
                if parse(k)[0] == "phone" and k not in self.voices:
                    self._open(k)
            self.changed.emit()

    def phone_voice(self, num: int, rate: int, pcm: bytes) -> None:
        """Llegó sonido de un celular. Solo suena (y se mide) si ese celular está cantando o se está probando."""
        v = self.voices.get(f"phone:m{num}")
        if v is not None:
            self.m.k.ke_phone_push(v, pcm, len(pcm) // 2, rate)

    def use(self, keys: list[str]) -> None:
        """Deja abiertas solo estas fuentes."""
        self.wanted = want = {k for k in keys if parse(k)[0] != "none"}
        for k in [k for k in self.voices if k not in want]:
            self._close(k)
        self.error = ""
        for k in want:
            if k not in self.voices:
                self._open(k)

    def _open(self, key: str) -> None:
        kind, dev, ch = parse(key)
        if kind == "phone":
            if dev not in self.phones:
                return
            v = self.m.k.ke_phone_open()
            if v >= 0:
                self.m.k.ke_voice_gain(v, 1.0 if self.phone_audio else 0.0)
        else:
            v = self.m.k.ke_mic_open(dev.encode(), {"mix": 0, "L": 1, "R": 2}.get(ch, 0))
        if v >= 0:
            self.voices[key] = v
        else:
            where = {"darwin": "la Mac deje usarlo (Ajustes del Sistema → Privacidad y seguridad → Micrófono → KaraokeH)",
                     "linux": "sea la entrada elegida en Configuración → Sonido, sin otro programa usándolo"}.get(
                sys.platform, "Windows deje usarlo (Configuración → Privacidad → Micrófono)")
            self.error = f"No se pudo abrir el micrófono. Fijate que esté conectado y que {where}."

    def _close(self, key: str) -> None:
        v = self.voices.pop(key, None)
        if v is not None:
            self.m.k.ke_voice_close(v)

    def set_phone_audio(self, on: bool) -> None:
        self.phone_audio = on
        for k, v in self.voices.items():
            if k.startswith("phone:"):
                self.m.k.ke_voice_gain(v, 1.0 if on else 0.0)

    def read(self, key: str) -> tuple[float | None, float]:
        v = self.voices.get(key)
        return self.m.read(v) if v is not None else (None, 0.0)

    def latency_ms(self, key: str) -> int:
        v = self.voices.get(key)
        return round(self.m.k.ke_voice_latency(v) * 1000) if v is not None else 0
