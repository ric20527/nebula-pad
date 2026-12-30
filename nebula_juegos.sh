#!/bin/bash
# Hace que los juegos abiertos desde Steam manden sus FPS al Pad.
#   bash nebula_juegos.sh activar | quitar | estado
# Solo agrega accesos propios de Steam para tu usuario; no cambia Steam ni los juegos.
set -eu
CONF="$HOME/.config/nebula/juegos.conf"
REG="$HOME/.cache/nebula/juego"
ACCESO="$HOME/.local/share/applications/steam.desktop"
MARCA="X-Nebula=true"
ORDEN="$HOME/.local/bin/steam"  # la usan los accesos directos de cada juego
ORIGEN=/usr/share/applications/steam.desktop
DE_STEAM="$HOME/.steam/debian-installation/deb-installer/steam.desktop"  # el que Steam enlaza al instalarse

orden_mia() { [ -f "$ORDEN" ] && grep -qx "# $MARCA" "$ORDEN"; }
if [ -f "$DE_STEAM" ]; then ORIGEN="$DE_STEAM"; fi  # el general puede estar oculto
enlace_de_steam() { [ -L "$ACCESO" ] && [ "$(readlink "$ACCESO")" = "$DE_STEAM" ]; }
mio() { [ -f "$ACCESO" ] && grep -qx "$MARCA" "$ACCESO"; }

case "${1:-}" in
activar)
  command -v mangohud >/dev/null || { echo "Falta MangoHud: sudo apt install --no-install-recommends mangohud"; exit 1; }
  [ -f "$ORIGEN" ] || { echo "Falta Steam: no encontré $ORIGEN"; exit 1; }
  if [ -e "$ACCESO" ] && ! mio && ! enlace_de_steam; then echo "Ya tenés un acceso propio en $ACCESO; no lo toco."; exit 1; fi
  if [ -e "$ORDEN" ] && ! orden_mia; then echo "Ya tenés un programa propio en $ORDEN; no lo toco."; exit 1; fi
  mkdir -p "$(dirname "$CONF")" "$REG" "$(dirname "$ACCESO")" "$(dirname "$ORDEN")"
  # transparente: con no_display MangoHud deja de medir
  printf '%s\n' "alpha=0" "background_alpha=0" "autostart_log=1" "log_interval=0" "output_folder=$REG" > "$CONF"
  if enlace_de_steam; then rm "$ACCESO"; fi  # solo el enlace; Steam respeta un archivo propio
  sed -e "s#^Exec=#Exec=env MANGOHUD=1 MANGOHUD_CONFIGFILE=$CONF #" -e "0,/^\[Desktop Entry\]/s//[Desktop Entry]\n$MARCA/" "$ORIGEN" > "$ACCESO.nuevo"
  # sin reescribirlo si ya está igual: GNOME tarda en releerlo y podría abrir el otro
  if cmp -s "$ACCESO.nuevo" "$ACCESO"; then rm "$ACCESO.nuevo"; else mv "$ACCESO.nuevo" "$ACCESO"; fi
  printf '%s\n' '#!/bin/sh' "# $MARCA" "exec env MANGOHUD=1 MANGOHUD_CONFIGFILE=$CONF /usr/games/steam \"\$@\"" > "$ORDEN"
  chmod 755 "$ORDEN"
  echo "Activado. Si Steam está abierto, cerralo del todo y abrilo desde el menú de aplicaciones." ;;
quitar)
  if mio; then
    rm "$ACCESO"
    if [ -f "$DE_STEAM" ]; then ln -s "$DE_STEAM" "$ACCESO"; fi
  fi
  if orden_mia; then rm "$ORDEN"; fi
  rm -f "$CONF"
  echo "Quitado. Steam queda como recién instalado." ;;
estado)
  command -v mangohud >/dev/null && echo "MangoHud: instalado" || echo "MangoHud: falta"
  [ -f "$ORIGEN" ] && echo "Steam: instalado" || echo "Steam: falta"
  mio && echo "Datos de juegos: activados" || echo "Datos de juegos: sin activar" ;;
*) sed -n '2,4p' "$0"; exit 1 ;;
esac
