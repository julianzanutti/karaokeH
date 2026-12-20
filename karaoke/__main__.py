"""El cerebro: IA + servidor para los celulares. Lo prende la pantalla (python -m karaoke.app)."""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
import threading
import time

import uvicorn

from .config import settings

log = logging.getLogger("karaoke")


async def serve(app, host: str, port: int, mic_port: int, ip: str) -> None:
    """La app por http (tele y celulares) y, si se puede, por https (celulares como micrófono)."""
    from .tls import ensure_cert

    main = uvicorn.Server(uvicorn.Config(app, host=host, port=port, log_level="warning"))
    servers = [main]
    cert = None
    if mic_port:
        try:
            cert = ensure_cert(settings.data_dir / "tls", [ip])
        except Exception:  # noqa: BLE001
            log.exception("No se pudo crear el certificado para los micrófonos de los celulares")
    if cert:
        app.state.flags["tls"] = True
        servers.append(uvicorn.Server(uvicorn.Config(app, host=host, port=mic_port, log_level="warning",
                                                     lifespan="off", ssl_certfile=str(cert[0]),
                                                     ssl_keyfile=str(cert[1]))))
    tasks = [asyncio.create_task(s.serve()) for s in servers]
    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    for s in servers:  # si uno se cierra (Ctrl+C), se cierran todos
        s.should_exit = True
    await asyncio.gather(*tasks, return_exceptions=True)


_LOCK = None


def only_one(data_dir) -> bool:
    """Un solo cerebro por biblioteca: dos a la vez preparan los mismos temas y llenan la placa de video."""
    global _LOCK
    data_dir.mkdir(parents=True, exist_ok=True)
    f = open(data_dir / "cerebro.lock", "a+b")  # noqa: SIM115 - queda abierto mientras viva el proceso
    try:
        if sys.platform == "win32":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _LOCK = f
    return True


def die_with_parent() -> None:
    """Fuera de Windows (que lo hace solo, ver app/enlace.py) el cerebro se cierra si la pantalla se cierra como sea."""
    parent = int(os.environ.get("KARAOKE_PARENT") or 0)
    if sys.platform == "win32" or not parent:
        return

    def watch() -> None:
        while True:
            time.sleep(2)
            try:
                os.kill(parent, 0)
            except ProcessLookupError:
                os._exit(0)
            except PermissionError:
                pass

    threading.Thread(target=watch, daemon=True, name="padre").start()


def main() -> None:
    ap = argparse.ArgumentParser(prog="karaoke", description="KaraokeH: karaoke casero")
    ap.add_argument("--port", type=int, default=settings.port)
    ap.add_argument("--mic-port", type=int, default=settings.mic_port, help="https para micrófonos (0 = no)")
    ap.add_argument("--host", default=settings.host)
    a = ap.parse_args()
    settings.port, settings.host, settings.mic_port = a.port, a.host, a.mic_port
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    die_with_parent()
    if not only_one(settings.data_dir):
        log.error("Ya hay otro cerebro de KaraokeH trabajando con %s: este no arranca", settings.data_dir)
        sys.exit(4)
    sys.setswitchinterval(0.001)  # que la red (la voz de los celulares) no espere a los hilos de la IA
    from .server import create_app, lan_ip

    app = create_app(settings)
    ip = lan_ip()
    print(f"\n  KaraokeH listo\n  Celulares: http://{ip}:{a.port}/m")
    if a.mic_port:
        print(f"  Micrófono en el celu: https://{ip}:{a.mic_port}/mic")
    print()
    try:
        asyncio.run(serve(app, a.host, a.port, a.mic_port, ip))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
