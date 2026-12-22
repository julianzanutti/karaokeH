#!/bin/bash
# Lo que KaraokeH usa del sistema y no puede traer adentro: ventanas, placa de video (dibujar, y libva para los videos),
# sonido y emojis. Casi todo ya está en cualquier Linux con escritorio; lo que suele faltar es libxcb-cursor.
#
#   paquetes.sh            muestra el comando que lo instala en esta distribución (no instala nada)
#   paquetes.sh --faltan   muestra qué bibliotecas no están (si no dice nada, está todo)
APP="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"

if [ "${1:-}" = "--faltan" ]; then
  QT=$(echo "$APP"/runtime/lib/python3*/site-packages/PySide6)
  LD_LIBRARY_PATH="$QT/Qt/lib" ldd "$QT"/Qt/plugins/platforms/libq{xcb,wayland}*.so "$QT"/Qt/plugins/xcbglintegrations/*.so \
    "$QT"/Qt/plugins/multimedia/libffmpeg*.so \
    "$QT"/Qt/lib/libQt6{Quick,Widgets,Multimedia,DBus}.so.6 2>/dev/null | awk '/not found/ && $1 ~ /^lib/ {print $1}' | sort -u
  # estas se abren recién al usarlas: ldd no las ve
  for so in libpulse.so.0 libGL.so.1 libEGL.so.1; do
    "$APP/runtime/bin/python3" -c "import ctypes; ctypes.CDLL('$so')" 2>/dev/null || echo "$so"
  done
elif command -v apt >/dev/null; then  # Ubuntu, Mint, Debian, Pop!_OS...
  echo "sudo apt install libxcb-cursor0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-randr0" \
    "libxcb-shape0 libxcb-sync1 libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 libxkbcommon-x11-0 libx11-xcb1 libsm6" \
    "libwayland-client0 libwayland-cursor0 libwayland-egl1 libegl1 libgl1 libopengl0 libglib2.0-0 libdbus-1-3" \
    "libfontconfig1 libpulse0 libva2 libva-drm2 libva-x11-2 libdrm2 libxrandr2 libxext6 libgssapi-krb5-2 fonts-noto-color-emoji"
elif command -v dnf >/dev/null; then  # Fedora, Nobara...
  echo "sudo dnf install xcb-util-cursor xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil libxkbcommon-x11" \
    "libX11-xcb libSM libwayland-client libwayland-cursor libwayland-egl libglvnd-egl libglvnd-glx libglvnd-opengl" \
    "mesa-dri-drivers glib2 dbus-libs fontconfig pulseaudio-libs libva libdrm libXrandr libXext krb5-libs google-noto-color-emoji-fonts"
elif command -v pacman >/dev/null; then  # Arch, Manjaro, EndeavourOS...
  echo "sudo pacman -S --needed xcb-util-cursor xcb-util-wm xcb-util-image xcb-util-keysyms xcb-util-renderutil" \
    "libxkbcommon-x11 libsm wayland libglvnd mesa glib2 dbus fontconfig libpulse libva libdrm libxrandr libxext krb5 noto-fonts-emoji"
else
  echo "(tu distribución no está en la lista: hacen falta libxcb-cursor, libxkbcommon-x11, EGL/OpenGL, libva y libpulse)"
fi
