#!/bin/bash
# Compila la app y la instala en el menú, para este usuario.
# Hace falta: sudo apt install cargo libwebkit2gtk-4.1-dev librsvg2-dev
set -e
AQUI="$(cd "$(dirname "$0")" && pwd)"; NEBULA="$(dirname "$AQUI")"
export CARGO_TARGET_DIR="${CARGO_TARGET_DIR:-$HOME/.cache/nebula/compilar}"
(cd "$AQUI" && cargo build --release --locked)
install -Dm755 "$CARGO_TARGET_DIR/release/nebula-app" "$HOME/.local/bin/nebula-app"
ICONOS="$HOME/.local/share/icons/hicolor"
for n in 48 64 128 256 512; do
  mkdir -p "$ICONOS/${n}x$n/apps"
  python3 -c 'import sys; from PIL import Image; n=int(sys.argv[2]); Image.open(sys.argv[1]).resize((n, n), Image.LANCZOS).save(sys.argv[3])' \
    "$AQUI/icons/icon.png" $n "$ICONOS/${n}x$n/apps/uy.local.Nebula.png"
done
touch "$ICONOS"  # para que el escritorio vuelva a mirar
cat > "$HOME/.local/share/applications/uy.local.Nebula.desktop" <<F
[Desktop Entry]
Type=Application
Name=Nebula
Comment=Configure the Nebula Pad screen
Comment[es]=Configurar la pantalla del Nebula Pad
Exec="$HOME/.local/bin/nebula-app" --carpeta "$NEBULA"
Icon=$ICONOS/256x256/apps/uy.local.Nebula.png
Terminal=false
Categories=Utility;
Keywords=pad;dashboard;buttons;colors;brightness;
Keywords[es]=pad;panel;botones;colores;brillo;
StartupWMClass=uy.local.Nebula
F
ESCRITORIO="$(xdg-user-dir DESKTOP)/Nebula.desktop"
install -m755 "$HOME/.local/share/applications/uy.local.Nebula.desktop" "$ESCRITORIO"
gio set "$ESCRITORIO" metadata::trusted true || true
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
echo "Listo: buscá Nebula en el menú."
