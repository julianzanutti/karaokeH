#!/bin/bash
# Instala KaraokeH para tu usuario, sin sudo. Se puede correr encima de otra versión: los temas, los puntajes y lo que
# ya se bajó quedan como están.
#
#   bash instalar.sh
#   bash instalar.sh --actualizar   (lo usa la app: espera a que se cierre, instala y la vuelve a abrir)
set -euo pipefail

falla() {
  echo "$1" >&2
  if [ -n "$ACTUALIZAR" ]; then  # sin terminal a la vista: un aviso, y se abre la versión que estaba
    ! command -v notify-send >/dev/null || notify-send KaraokeH "No se pudo actualizar: $1" || true
    abrir
  fi
  exit 1
}

abrir() { [ ! -x "$DEST/karaokeh" ] || setsid -f "$DEST/karaokeh" >/dev/null 2>&1 < /dev/null; }

abierta() {  # ¿quedó algo de KaraokeH andando? (la app, el cerebro o la preparación)
  [ -d "$DEST" ] && [[ "$(readlink /proc/[0-9]*/exe 2>/dev/null || true)" == *"$(readlink -f "$DEST")/runtime/"* ]]
}

nvidia_sin_driver() {
  command -v nvidia-smi >/dev/null && return 1
  local d
  for d in /sys/bus/pci/devices/*; do
    [[ "$(cat "$d/vendor" 2>/dev/null)" == 0x10de && "$(cat "$d/class" 2>/dev/null)" == 0x03* ]] && return 0
  done
  return 1
}

main() {
  HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  DEST="$HOME/.local/lib/karaokeh"
  BIN="$HOME/.local/bin/karaokeh"
  MENU="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  ACTUALIZAR=""
  [ "${1:-}" != "--actualizar" ] || ACTUALIZAR=1

  [ -z "${SUDO_USER:-}" ] || falla "Sin sudo: KaraokeH se instala en tu carpeta personal. Corré: bash instalar.sh"
  [ "$(uname -m)" = x86_64 ] || falla "KaraokeH para Linux es para PC de 64 bits (x86_64), y esta es $(uname -m)."
  local glibc; glibc=$(getconf GNU_LIBC_VERSION 2>/dev/null | cut -d' ' -f2 || true)
  [ "$(printf '%s\n' 2.35 "${glibc:-0}" | sort -V | head -1)" = 2.35 ] ||
    falla "Este Linux es viejo para KaraokeH: hace falta Ubuntu 22.04, Mint 21, Debian 12, Fedora 36 o más nuevo."
  local intentos=1; [ -z "$ACTUALIZAR" ] || intentos=60  # al actualizarse se está cerrando: hasta 30 segundos
  while abierta; do
    intentos=$((intentos - 1))
    [ $intentos -gt 0 ] || falla "KaraokeH está abierto. Cerralo y volvé a intentar."
    sleep 0.5
  done

  echo "Instalando KaraokeH en $DEST"
  rm -rf "$DEST.nueva" "$DEST.vieja"
  mkdir -p "$(dirname "$DEST")" "$(dirname "$BIN")" "$MENU"
  cp -a "$HERE/app" "$DEST.nueva" || { rm -rf "$DEST.nueva"; falla "No se pudo copiar. ¿Hay lugar en el disco?"; }
  if [ -d "$DEST" ]; then
    mv "$DEST" "$DEST.vieja"
    mv "$DEST.nueva" "$DEST"
    [ ! -d "$DEST.vieja/ia" ] || mv "$DEST.vieja/ia" "$DEST/ia"  # PyTorch, que ya se bajó (hasta 7 GB)
    rm -rf "$DEST.vieja"
  else
    mv "$DEST.nueva" "$DEST"
  fi

  ln -sfn "$DEST/karaokeh" "$BIN"
  cat > "$MENU/karaokeh.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=KaraokeH
GenericName=Karaoke y ensayo
Comment=Karaoke y ensayo de covers, con IA en tu PC
Exec="$DEST/karaokeh"
Icon=$DEST/karaokeh.png
Terminal=false
Categories=AudioVideo;Audio;Music;
Keywords=karaoke;ensayo;acordes;letra;cantar;
StartupWMClass=KaraokeH
Actions=reparar;

[Desktop Action reparar]
Name=Reparar KaraokeH
Exec="$DEST/karaokeh" --reparar
EOF
  ! command -v update-desktop-database >/dev/null || update-desktop-database -q "$MENU" || true

  if [ -n "$ACTUALIZAR" ]; then
    case "$HERE" in */KaraokeH/actualizacion/KaraokeH) rm -rf "$HERE" ;; esac  # lo que bajó la app para actualizarse
    abrir
    echo "Actualizado"
    return
  fi

  echo
  echo "Listo: buscá KaraokeH en el menú de aplicaciones (o corré $BIN)."
  echo "La primera vez baja lo que le toca a esta PC: entre 2 y 6 GB, según la placa de video."
  if [ -n "$(bash "$DEST/paquetes.sh" --faltan)" ]; then
    echo
    echo "ANTES de abrirlo, instalá lo que le falta a tu sistema:"
    echo
    echo "  $(bash "$DEST/paquetes.sh")"
  fi
  if nvidia_sin_driver; then
    echo
    echo "Tenés una placa NVIDIA sin su driver: así KaraokeH usa el procesador, que es mucho más lento. Instalalo antes"
    echo "(en Ubuntu y Mint: «Controladores adicionales»). Si ya lo abriste, después corré: $BIN --reparar"
  fi
}

main "$@"; exit  # en una función: al actualizar, este archivo se borra mientras corre
