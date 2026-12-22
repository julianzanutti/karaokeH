#!/bin/bash
# Arma KaraokeH para Linux (x86_64): salida/KaraokeH-Linux.tar.gz
#
#   bash instalador/linux/armar_linux.sh
#
# Corre en Ubuntu 22.04 (GitHub Actions: ubuntu-22.04), la más vieja donde anda Qt: lo que se compila ahí sirve para
# cualquier distribución con glibc 2.35 o más nueva. Hacen falta uv, g++, curl y las letras (paquetes
# fonts-roboto-unhinted y fonts-dejavu-core).
#
# El paquete lleva Python y todas las librerías ya instaladas, menos PyTorch: con CUDA pasa los 2 GB que GitHub deja
# subir. Ese lo baja karaoke/preparar.py en cada PC, según la placa.
#
# Versiones: las de requisitos.lock, que son las probadas en Windows. Acá se resuelven para Linux, un candado por cada
# PyTorch. Si están guardados en instalador/linux/candados/ se usan esos y el paquete sale siempre igual (y nadie vuelve
# a bajar PyTorch porque sí); si no, se hacen de nuevo y quedan en armado/linux/ para guardarlos. Para renovarlos después
# de `armar.py --librerias`: borrar esa carpeta y traer los que deja el workflow (artefacto "candados").
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$ROOT/instalador/linux"
OUT="$ROOT/instalador/salida"
WORK="$ROOT/instalador/armado/linux"
PYTHON=3.12
UV=$(command -v uv) || { echo "Falta uv: https://docs.astral.sh/uv/"; exit 1; }

rm -rf "$WORK" "$OUT/KaraokeH-Linux.tar.gz"
APP="$WORK/KaraokeH/app"  # = ROOT de karaoke/config.py
mkdir -p "$APP" "$OUT"

echo "== Motor de sonido"
# GCC 11 recién vectoriza con -O3 o pidiéndolo; libstdc++ va adentro para no depender de la de cada distribución
g++ -std=c++17 -O2 -ftree-vectorize -shared -fPIC -fvisibility=hidden -static-libstdc++ -static-libgcc \
  "$ROOT/motor/motor.cpp" -o "$WORK/libkmotor.so" -lpthread -lm -ldl

echo "== Código"
cp -r "$ROOT/karaoke" "$ROOT/web" "$APP/"
find "$APP" \( -name __pycache__ -o -name '*.dll' -o -name '*.exe' -o -name '*.dylib' \) -prune -exec rm -rf {} +
cp "$WORK/libkmotor.so" "$APP/karaoke/app/bin/"
cp "$ROOT/LICENSE" "$APP/"
cp "$UV" "$APP/uv"
for f in karaokeh desinstalar.sh paquetes.sh; do cp "$HERE/$f" "$APP/"; done
cp "$HERE/instalar.sh" "$HERE/LEEME.txt" "$WORK/KaraokeH/"
chmod +x "$APP/karaokeh" "$APP/uv" "$APP"/*.sh "$WORK/KaraokeH/instalar.sh"
echo "Los temas y los modelos van a ~/.local/share/KaraokeH" > "$APP/instalado"

echo "== Letras e íconos"
# los íconos de Windows (Segoe MDL2) no existen en Linux: van los de Material, de Google (licencia Apache 2.0)
FONTS="$APP/karaoke/app/qml/fonts"
mkdir -p "$FONTS"
curl -fsSL -o "$FONTS/MaterialIcons-Regular.ttf" \
  https://raw.githubusercontent.com/google/material-design-icons/master/font/MaterialIcons-Regular.ttf
# y las letras de siempre, para que se vea igual en todas las distribuciones (las que nombra Theme.qml)
for f in $(grep -o 'file: "[A-Za-z-]*"' "$ROOT/karaoke/app/qml/Theme.qml" | cut -d'"' -f2); do
  p=$(find /usr/share/fonts -name "$f.ttf" -print -quit)
  [ -n "$p" ] || { echo "Falta la letra $f (paquetes fonts-roboto-unhinted y fonts-dejavu-core)"; exit 1; }
  cp "$p" "$FONTS/"
done

echo "== Python portátil"
"$UV" python install "$PYTHON" --install-dir "$WORK/python" --no-bin
cp -R "$(ls -d "$WORK"/python/cpython-"$PYTHON".*-linux-x86_64-gnu | sort -V | tail -1)" "$APP/runtime"
PY="$APP/runtime/bin/python3"
LIB="$APP/runtime/lib/python$PYTHON"
rm -rf "$LIB/test" "$LIB/idlelib" "$LIB/tkinter" "$APP/runtime/include"
echo "../../../../ia" > "$LIB/site-packages/karaokeh.pth"  # donde preparar.py deja PyTorch

echo "== Versiones"
if ls "$HERE"/candados/todo-*.lock >/dev/null 2>&1; then
  cp "$HERE"/candados/todo-*.lock "$WORK/"
else
  versiones() { grep -oE '^[a-z0-9._-]+==[^ \\]+' "$1" | grep -v '^torch=='; }
  resolver() {  # resolver <cpu, cu126 o cu128> <versiones que ya están elegidas>
    "$UV" pip compile "$WORK/requisitos.txt" --no-config --torch-backend "$1" --constraints "$2" --python-version "$PYTHON" \
      --python-platform x86_64-manylinux_2_35 --generate-hashes --no-annotate --no-header -q -o "$WORK/todo-$1.lock"
  }
  sed 's/#.*//' "$ROOT/instalador/requisitos.in" | grep -v -E '^\s*(msvc-runtime.*)?$' > "$WORK/requisitos.txt"
  versiones "$ROOT/instalador/requisitos.lock" > "$WORK/windows.txt"
  resolver cpu "$WORK/windows.txt"
  versiones "$WORK/todo-cpu.lock" > "$WORK/linux.txt"
  resolver cu126 "$WORK/linux.txt"
  resolver cu128 "$WORK/linux.txt"
fi
"$PY" "$ROOT/instalador/armar.py" --candados "$WORK" "$APP"

echo "== Librerías"
UV_CACHE_DIR="$WORK/cache" "$UV" pip install --python "$PY" --break-system-packages --no-config --no-deps --require-hashes \
  -r "$WORK/librerias.lock"
QT="$LIB/site-packages/PySide6"  # el navegador que trae Qt es casi la mitad de lo que pesa, y no se usa
rm -rf "$QT"/QtWebEngine* "$QT"/Qt/lib/libQt6WebEngine* "$QT"/Qt/libexec/QtWebEngineProcess "$QT"/Qt/resources/qtwebengine* \
       "$QT"/Qt/resources/v8_context* "$QT"/Qt/translations/qtwebengine_locales "$QT"/Qt/qml/QtWebEngine
faltan=$(bash "$APP/paquetes.sh" --faltan)  # todas juntas: el import de abajo se frena en la primera
[ -z "$faltan" ] || { echo "Bibliotecas del sistema que no están (ver paquetes.sh):"; echo "$faltan"; exit 1; }
"$PY" - <<'EOF'
import ctranslate2, faster_whisper, imageio_ffmpeg, numpy, sdl2, soundfile, soxr, yt_dlp
from PySide6 import QtDBus, QtMultimedia, QtQuick, QtWebSockets, QtWidgets
print("Qt", QtQuick.__name__, "· ffmpeg", imageio_ffmpeg.get_ffmpeg_version())
EOF

echo "== Ícono"
"$PY" -c "import sys; from PIL import Image; Image.open(sys.argv[1]).save(sys.argv[2])" \
  "$ROOT/karaoke/app/bin/karaokeh.ico" "$APP/karaokeh.png"

echo "== Compilando el Python (abre más rápido)"
"$PY" -m compileall -q -j 0 "$APP/karaoke" "$APP/runtime/lib" >/dev/null || true

echo "== Paquete"
tar -C "$WORK" --owner=0 --group=0 --numeric-owner -czf "$OUT/KaraokeH-Linux.tar.gz" KaraokeH
[ "$(stat -c %s "$OUT/KaraokeH-Linux.tar.gz")" -lt 2000000000 ] || { echo "Pasa los 2 GB: GitHub no lo acepta"; exit 1; }
echo "Listo: $OUT/KaraokeH-Linux.tar.gz ($(du -h "$OUT/KaraokeH-Linux.tar.gz" | cut -f1))"
