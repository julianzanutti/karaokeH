"""Mandos de PlayStation, Xbox, Switch y cualquier otro que conozca SDL, por cable o Bluetooth.

Corre en su propio hilo. Todos los mandos conectados manejan la pantalla a la vez. Avisa con acciones ("up", "ok",
"lb"...), repite las flechas si se dejan apretadas y sabe qué dibujo tiene cada botón según el mando que se usó último.
En Linux andan sin configurar nada (/dev/input ya es de quien inició sesión). La luz y la vibración fina de los de
PlayStation van por hidraw, que pide las reglas de udev del paquete steam-devices: sin eso, SDL los usa como mando común.
"""
from __future__ import annotations

import os
import sys
import threading
import time

from PySide6.QtCore import QObject, Signal

BUTTONS = {0: "ok", 1: "back", 2: "x", 3: "y", 4: "select", 6: "start", 7: "l3", 8: "r3", 9: "lb", 10: "rb",
           11: "up", 12: "down", 13: "left", 14: "right", 15: "select", 20: "select"}
REPEAT = {"up", "down", "left", "right", "lb", "rb"}
FIRST, EVERY = 0.36, 0.1
DEAD, TRIGGER = 0.55, 0.4


def family(kind: int, name: str) -> str:
    """Dibujos que usa cada mando: "ps", "xbox" o "switch"."""
    if kind in (3, 4, 7) or any(w in name.lower() for w in ("playstation", "dualshock", "dualsense", "ps4", "ps5")):
        return "ps"
    if kind in (5, 11, 12, 13) or "nintendo" in name.lower():
        return "switch"
    return "xbox"


class Pads(QObject):
    action = Signal(str)  # se apretó (o se repite)
    released = Signal(str)
    changed = Signal(str, int)  # dibujos a usar ("" = no hay mandos), cuántos hay

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._cmds: list[tuple] = []
        self._lock = threading.Lock()
        self._quit = False
        self._thread = threading.Thread(target=self._run, name="mandos", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._quit = True
        if self._thread.is_alive():
            self._thread.join(2)

    def rumble(self, strength: float = 0.5, ms: int = 120) -> None:
        with self._lock:
            self._cmds.append(("rumble", strength, ms))

    def light(self, color: str) -> None:
        """Color de la barra de luz (DualShock 4 / DualSense)."""
        with self._lock:
            self._cmds.append(("light", color))

    def _run(self) -> None:
        dll = os.path.join(os.path.dirname(sys.executable), "Lib", "site-packages", "sdl2dll", "dll")
        if os.path.isdir(dll):
            os.environ.setdefault("PYSDL2_DLL_PATH", dll)
        import warnings

        warnings.filterwarnings("ignore", module="sdl2")
        try:
            import sdl2
        except Exception:  # noqa: BLE001 - sin SDL la app anda igual con teclado y mouse
            return
        self.sdl = sdl2
        for k, v in (("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1"), ("SDL_JOYSTICK_HIDAPI_PS4_RUMBLE", "1"),
                     ("SDL_JOYSTICK_HIDAPI_PS5_RUMBLE", "1"), ("SDL_JOYSTICK_THREAD", "1"),
                     ("SDL_NO_SIGNAL_HANDLERS", "1")):
            sdl2.SDL_SetHint(k.encode(), v.encode())
        if sdl2.SDL_Init(sdl2.SDL_INIT_GAMECONTROLLER | sdl2.SDL_INIT_JOYSTICK) != 0:
            return
        pads: dict[int, tuple] = {}
        held: dict[str, float] = {}
        ev = sdl2.SDL_Event()
        try:
            while not self._quit:
                while sdl2.SDL_PollEvent(ev):
                    if ev.type == sdl2.SDL_CONTROLLERDEVICEADDED:
                        c = sdl2.SDL_GameControllerOpen(ev.cdevice.which)
                        if c:
                            name = (sdl2.SDL_GameControllerName(c) or b"").decode("utf-8", "replace")
                            fam = family(sdl2.SDL_GameControllerGetType(c), name)
                            pads[sdl2.SDL_JoystickInstanceID(sdl2.SDL_GameControllerGetJoystick(c))] = (c, fam)
                            self.changed.emit(fam, len(pads))
                    elif ev.type == sdl2.SDL_CONTROLLERDEVICEREMOVED:
                        gone = pads.pop(ev.cdevice.which, None)
                        if gone:
                            sdl2.SDL_GameControllerClose(gone[0])
                            self.changed.emit(next((f for _, f in pads.values()), ""), len(pads))
                    elif ev.type == sdl2.SDL_CONTROLLERBUTTONDOWN and ev.cbutton.which in pads:
                        self.changed.emit(pads[ev.cbutton.which][1], len(pads))  # el último que se usó
                self._commands(sdl2, pads)
                self._poll(sdl2, pads, held)
                sdl2.SDL_Delay(6 if pads else 60)
        finally:
            for c, _ in pads.values():
                sdl2.SDL_GameControllerClose(c)
            sdl2.SDL_Quit()

    def _commands(self, sdl2, pads) -> None:
        with self._lock:
            cmds, self._cmds = self._cmds, []
        for cmd in cmds:
            for c, _ in pads.values():
                if cmd[0] == "rumble":
                    s = int(max(0.0, min(1.0, cmd[1])) * 0xFFFF)
                    sdl2.SDL_GameControllerRumble(c, s // 2, s, cmd[2])
                else:
                    n = int(cmd[1].lstrip("#"), 16)
                    sdl2.SDL_GameControllerSetLED(c, n >> 16 & 255, n >> 8 & 255, n & 255)

    def _poll(self, sdl2, pads, held: dict[str, float]) -> None:
        want: set[str] = set()
        for c, _ in pads.values():
            for b, act in BUTTONS.items():
                if sdl2.SDL_GameControllerGetButton(c, b):
                    want.add(act)
            ax = [sdl2.SDL_GameControllerGetAxis(c, i) / 32767 for i in range(6)]
            x, y = ax[0], ax[1]
            if max(abs(x), abs(y)) > DEAD:  # la palanca: solo la dirección que manda
                want.add(("right" if x > 0 else "left") if abs(x) > abs(y) else ("down" if y > 0 else "up"))
            if abs(ax[3]) > DEAD:
                want.add("down2" if ax[3] > 0 else "up2")
            if ax[4] > TRIGGER:
                want.add("lt")
            if ax[5] > TRIGGER:
                want.add("rt")
        now = time.monotonic()
        for a in want:
            if a not in held:
                held[a] = now + FIRST
                self.action.emit(a)
            elif (a in REPEAT or a in ("up2", "down2", "lt", "rt")) and now >= held[a]:
                held[a] = now + EVERY
                self.action.emit(a)
        for a in [a for a in held if a not in want]:
            del held[a]
            self.released.emit(a)
