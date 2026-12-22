#!/bin/bash
# Saca KaraokeH de este usuario. Los temas, los puntajes y los modelos solo se borran si decís que sí.
set -euo pipefail

main() {
  local DEST="$HOME/.local/lib/karaokeh" BIN="$HOME/.local/bin/karaokeh" SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
  local DATOS="$SHARE/KaraokeH" r=""
  [ -f "$DEST/instalado" ] || { echo "KaraokeH no está instalado en $DEST"; exit 1; }
  if [[ "$(readlink /proc/[0-9]*/exe 2>/dev/null || true)" == *"$(readlink -f "$DEST")/runtime/"* ]]; then
    echo "KaraokeH está abierto. Cerralo y volvé a intentar."
    exit 1
  fi
  cd "$HOME"
  rm -rf "$DEST" "$SHARE/applications/karaokeh.desktop"
  [ ! -L "$BIN" ] || rm "$BIN"
  echo "KaraokeH quedó desinstalado."
  if [ -d "$DATOS" ]; then
    if [ -t 0 ]; then
      echo
      echo "¿Borrar también los temas, los puntajes y los modelos de IA? ($DATOS)"
      read -r -p "Si pensás volver a instalarlo, dejalos. Escribí SI para borrarlos: " r || true
    fi
    if [ "$r" = "SI" ]; then
      rm -rf "$DATOS"
      echo "Borrados."
    else
      echo "Los temas quedan en $DATOS"
    fi
  fi
}

main "$@"; exit
