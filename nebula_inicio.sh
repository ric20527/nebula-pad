#!/bin/bash
# Abre el panel solo al iniciar sesión en la PC, sin terminal.
#   bash nebula_inicio.sh activar   (también después de mover la carpeta)
#   bash nebula_inicio.sh quitar
#   bash nebula_inicio.sh estado
set -e
AQUI="$(cd "$(dirname "$0")" && pwd)"
UNIDAD="$HOME/.config/systemd/user/nebula-panel.service"
case "$1" in
activar)
    mkdir -p "$(dirname "$UNIDAD")"
    cat > "$UNIDAD" <<FIN
[Unit]
Description=Panel del Nebula Pad
StartLimitIntervalSec=0

[Service]
ExecStart=/usr/bin/python3 -u "$AQUI/nebula_panel.py" --reloj
Restart=always
RestartSec=10
TimeoutStopSec=15
LogRateLimitIntervalSec=1h
LogRateLimitBurst=100

[Install]
WantedBy=default.target
FIN
    systemctl --user daemon-reload
    systemctl --user enable nebula-panel.service
    systemctl --user restart nebula-panel.service
    echo "Listo: el panel se abre solo al iniciar sesión." ;;
quitar)
    systemctl --user disable --now nebula-panel.service
    rm -f "$UNIDAD"
    systemctl --user daemon-reload
    echo "El panel ya no se abre solo." ;;
estado)
    systemctl --user status nebula-panel.service --no-pager -n 8 ;;
*)  sed -n '2,5p' "$0"; exit 1 ;;
esac
