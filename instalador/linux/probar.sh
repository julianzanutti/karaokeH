#!/bin/bash
# Para GitHub Actions: abre la KaraokeH ya instalada como lo haría cualquiera, en una pantalla virtual con X11 de verdad,
# y comprueba que conteste, que no se abra dos veces y que al cerrarla no quede nada andando.
#
#   bash instalador/linux/probar.sh <carpeta para los registros> [KaraokeH-Linux.tar.gz: prueba también a actualizarse]
set -uo pipefail
OUT=$1
PAQUETE=${2:-}
DEST="$HOME/.local/lib/karaokeh"
PY="$DEST/runtime/bin/python3"
DATOS="${XDG_DATA_HOME:-$HOME/.local/share}/KaraokeH"
mkdir -p "$OUT"
export DISPLAY=:97 QT_QPA_PLATFORM=xcb
Xvfb :97 -screen 0 1920x1080x24 >/dev/null 2>&1 &
trap "kill $!" EXIT
sleep 2

contesta() {  # sin curl (no está en todas) ni el Python de KaraokeH (instalar.sh creería que la app sigue abierta)
  timeout 3 bash -c 'exec 3<>/dev/tcp/127.0.0.1/8765 && printf "GET /api/info HTTP/1.0\r\nHost: 127.0.0.1:8765\r\n\r\n" >&3 && cat <&3' \
    2>/dev/null | grep -a '"version"'
}
esperar() { for _ in $(seq 90); do contesta > "$OUT/info.json" && return 0; sleep 2; done; return 1; }
andando() { [[ "$(readlink /proc/[0-9]*/exe 2>/dev/null)" == *"$(readlink -f "$DEST")/runtime/"* ]]; }
apagada() { for _ in $(seq 40); do andando || return 0; sleep 0.5; done; return 1; }
registros() {
  for f in "$OUT/app.txt" "$DATOS/library/logs/pantalla.log" "$DATOS/library/logs/cerebro.log" "$DATOS/actualizar.log"; do
    [ ! -s "$f" ] || { echo "--- $(basename "$f")"; tail -40 "$f"; }
  done
}
mal() { registros; echo "::error::$1"; exit 1; }

echo "== Abrir"
"$HOME/.local/bin/karaokeh" --windowed > "$OUT/app.txt" 2>&1 &
APP=$!
esperar || mal "El cerebro no contestó /api/info"
cat "$OUT/info.json"; echo
sleep 8
kill -0 $APP 2>/dev/null || mal "La app se cerró sola"
! command -v import >/dev/null || import -window root "$OUT/app-real.png" || true

echo "== Abrir otra vez: tiene que traer la que ya está"
timeout 30 "$HOME/.local/bin/karaokeh" --windowed || mal "La segunda no se fue sola (código $?)"
kill -0 $APP 2>/dev/null || mal "La segunda cerró a la primera"

echo "== Cerrar"
kill $APP
apagada || mal "Quedó algo andando después de cerrar"
registros

if [ -n "$PAQUETE" ]; then
  echo "== Actualizar como lo hace la app"
  touch "$DEST/ia/marca"
  mkdir -p "$DATOS/actualizacion"
  cp "$PAQUETE" "$DATOS/actualizacion/KaraokeH-9.9.9.tar.gz"
  (cd "$DEST" && "$PY" -c "import sys; from pathlib import Path; from karaoke import actualizar as a; a.launch(a.unpack(Path(sys.argv[1])))" \
    "$DATOS/actualizacion/KaraokeH-9.9.9.tar.gz") || mal "No se pudo largar la actualización"
  esperar || mal "Después de actualizar no volvió a abrir"
  [ -e "$DEST/ia/marca" ] || mal "Al actualizar se perdió PyTorch"
  [ ! -e "$DATOS/actualizacion/KaraokeH" ] || mal "Quedó tirado lo que se bajó para actualizar"
  pkill -TERM -f "$DEST/karaokeh"
  apagada || mal "Quedó algo andando después de actualizar"
  cat "$DATOS/actualizar.log"
fi
echo "Todo bien"
