#!/bin/bash
# Arma KaraokeH para Mac con chip de Apple (M1 en adelante): salida/KaraokeH.app y salida/KaraokeH-Mac.dmg
#
#   bash instalador/mac/armar_mac.sh
#
# Corre en una Mac (o en GitHub Actions, macos-15). Hace falta uv y las herramientas de línea de comandos de Xcode.
# A diferencia de Windows, todo va adentro (PyTorch para Mac pesa poco): no hay que preparar nada la primera vez.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
HERE="$ROOT/instalador/mac"
OUT="$ROOT/instalador/salida"
WORK="$ROOT/instalador/armado-mac"
PYTHON=3.12
V=$(sed -n 's/^__version__ = "\([0-9.]*\)".*/\1/p' "$ROOT/karaoke/__init__.py")
UV=$(command -v uv) || { echo "Falta uv: https://docs.astral.sh/uv/"; exit 1; }

rm -rf "$WORK" "$OUT/KaraokeH.app" "$OUT/KaraokeH-Mac.dmg"
mkdir -p "$WORK" "$OUT"
APP="$WORK/KaraokeH.app"
RES="$APP/Contents/Resources"
APPDIR="$RES/app"  # = ROOT de karaoke/config.py
mkdir -p "$APP/Contents/MacOS" "$APPDIR"

echo "== Motor de sonido"
clang++ -std=c++17 -O2 -shared -fPIC -arch arm64 -mmacosx-version-min=12.0 -fvisibility=hidden \
  -Wno-deprecated-declarations "$ROOT/motor/motor.cpp" -o "$WORK/libkmotor.dylib" \
  -framework CoreFoundation -framework CoreAudio -framework AudioToolbox -lpthread

echo "== Código"
rsync -a --exclude __pycache__ --exclude '*.pyc' --exclude '*.dll' --exclude '*.exe' "$ROOT/karaoke" "$ROOT/web" "$APPDIR/"
cp "$WORK/libkmotor.dylib" "$APPDIR/karaoke/app/bin/libkmotor.dylib"
# los íconos de Windows (Segoe MDL2) no existen en la Mac: van los de Material, de Google (licencia Apache 2.0)
mkdir -p "$APPDIR/karaoke/app/qml/fonts"
curl -fsSL -o "$APPDIR/karaoke/app/qml/fonts/MaterialIcons-Regular.ttf" \
  https://raw.githubusercontent.com/google/material-design-icons/master/font/MaterialIcons-Regular.ttf
cp "$ROOT/LICENSE" "$APPDIR/"
cp "$UV" "$APPDIR/uv"
echo "Los temas y los modelos van a ~/Library/Application Support/KaraokeH" > "$APPDIR/instalado"

echo "== Python portátil"
"$UV" python install "$PYTHON" --install-dir "$WORK/python" --no-bin
PYSRC=$(ls -d "$WORK"/python/cpython-"$PYTHON".*-macos-aarch64-none | sort -V | tail -1)
cp -R "$PYSRC" "$APPDIR/runtime"
PY="$APPDIR/runtime/bin/python3"
rm -rf "$APPDIR/runtime/lib/python$PYTHON/test" "$APPDIR/runtime/lib/python$PYTHON/idlelib" \
       "$APPDIR/runtime/lib/python$PYTHON/tkinter" "$APPDIR/runtime/include"

echo "== Librerías"
grep -v -E '^\s*(msvc-runtime)' "$ROOT/instalador/requisitos.in" | sed 's/#.*//' | grep -v '^\s*$' > "$WORK/requisitos.txt"
UV_CACHE_DIR="$WORK/cache" "$UV" pip install --python "$PY" --break-system-packages --no-config -r "$WORK/requisitos.txt"
"$PY" - <<'EOF'
import torch, PySide6, sdl2, faster_whisper, yt_dlp, imageio_ffmpeg, soundfile
print("torch", torch.__version__, "MPS:", torch.backends.mps.is_built())
EOF

echo "== Ícono"
"$PY" - "$ROOT/karaoke/app/bin/karaokeh.ico" "$RES/KaraokeH.icns" <<'EOF'
import sys
from PIL import Image
im = Image.open(sys.argv[1])
im = im.resize((1024, 1024), Image.LANCZOS) if max(im.size) < 1024 else im
im.save(sys.argv[2], format="ICNS")
EOF

echo "== Lanzador"
cat > "$APP/Contents/MacOS/KaraokeH" <<'EOF'
#!/bin/bash
# Abre KaraokeH con el Python que viene adentro, sin mezclarse con otro que haya en la Mac.
APPDIR="$(cd "$(dirname "$0")/../Resources/app" && pwd)"
unset PYTHONPATH PYTHONHOME
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1 PYTORCH_ENABLE_MPS_FALLBACK=1
cd "$APPDIR"
exec "$APPDIR/runtime/bin/python3" -m karaoke.app "$@"
EOF
chmod +x "$APP/Contents/MacOS/KaraokeH"
sed "s/@VERSION@/$V/g" "$HERE/Info.plist" > "$APP/Contents/Info.plist"

echo "== Compilando el Python (la app no puede escribir adentro suyo)"
"$PY" -m compileall -q -j 0 "$APPDIR/karaoke" "$APPDIR/runtime/lib" >/dev/null || true

echo "== Firma local (sin cuenta de Apple)"
xattr -cr "$APP"
codesign --force --deep --sign - "$APP"

echo "== Disco"
STAGE="$WORK/dmg"
mkdir -p "$STAGE"
mv "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Aplicaciones"
cp "$HERE/LEEME.txt" "$STAGE/Si no abre, LEEME.txt"
hdiutil create -volname "KaraokeH $V" -srcfolder "$STAGE" -ov -format UDZO "$OUT/KaraokeH-Mac.dmg" >/dev/null
mv "$STAGE/KaraokeH.app" "$OUT/"
echo "Listo: $OUT/KaraokeH-Mac.dmg ($(du -h "$OUT/KaraokeH-Mac.dmg" | cut -f1))"
