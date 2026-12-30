#!/bin/bash
# Instala el panel en el arranque del Nebula Pad, sin los programas de Creality.
#   bash nebula_instalar.sh instalar   (también sirve para actualizar)
#   bash nebula_instalar.sh quitar     (deja el arranque original)
# IP distinta:  NEBULA=192.168.x.x bash nebula_instalar.sh ...
# No toca WiFi, SSH, firmware ni el restablecimiento de emergencia (S58).
set -eu
cd "$(dirname "$0")"
[ -f nebula_local.py ] || { echo "Falta nebula_local.py: copiá nebula_local.ejemplo.py y poné tus datos."; exit 1; }
NEBULA="${NEBULA:-$(python3 -c 'from nebula_local import PAD; print(PAD)')}"
SSH=(ssh -i "$HOME/.ssh/nebula_pad" -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=8 -o LogLevel=ERROR "root@$NEBULA")
SERVICIOS="S50nginx S55klipper_service S56moonraker_service S57klipper_mcu S70cx_ai_middleware S97webrtc S99mdns S99start_app"
subir() { "${SSH[@]}" "cat > $2.nuevo && mv $2.nuevo $2" < "$1"; }

case "${1:-}" in
instalar)
  python3 nebula_plano.py
  "${SSH[@]}" 'mkdir -p /usr/data/nebula'
  subir nebula_dibujos.zip /usr/data/nebula/nebula_dibujos.zip
  "${SSH[@]}" 'rm -f /usr/data/nebula/nebula_dibujos.id'  # el panel lo completa al conectarse
  subir nebula_local.py /usr/data/nebula/nebula_local.py
  subir nebula_clima.py /usr/data/nebula/nebula_clima.py
  subir nebula_reloj.py /usr/data/nebula/nebula_reloj.py
  "${SSH[@]}" 'cat > /usr/data/nebula/bucle.sh' <<'F'
#!/bin/sh
# Mantiene abierto el panel; si se cierra lo vuelve a abrir.
killall boot_display 2>/dev/null
while true; do
  python3 /usr/data/nebula/nebula_reloj.py --fijo
  echo "panel cerrado ($?), reabro"; sleep 3
done
F
  "${SSH[@]}" 'cat > /etc/init.d/nebula.nuevo && chmod 755 /etc/init.d/nebula.nuevo' <<'F'
#!/bin/sh
# Panel propio en lugar de la interfaz de Creality
case "$1" in
  start)
    [ -f /tmp/nebula_bucle.pid ] && kill -0 $(cat /tmp/nebula_bucle.pid) 2>/dev/null && exit 0
    HOME=/root sh /usr/data/nebula/bucle.sh </dev/null >/tmp/nebula_fijo.log 2>&1 &
    echo $! > /tmp/nebula_bucle.pid
    ;;
  stop)
    kill $(cat /tmp/nebula_bucle.pid) 2>/dev/null
    [ -f /tmp/nebula_fijo.pid ] && kill $(cat /tmp/nebula_fijo.pid)
    rm -f /tmp/nebula_bucle.pid
    ;;
  *) echo "Uso: $0 {start|stop}"; exit 1 ;;
esac
exit 0
F
  "${SSH[@]}" "set -e; cd /etc/init.d
    sh -n nebula.nuevo; sh -n /usr/data/nebula/bucle.sh
    python3 -c 'for a in (\"reloj\", \"clima\", \"local\"): compile(open(\"/usr/data/nebula/nebula_%s.py\" % a).read(), a, \"exec\")'
    mv nebula.nuevo S99nebula
    rm -f /usr/data/nebula/nebula_letra.ttf
    for s in $SERVICIOS; do if [ -f \$s ]; then mv \$s off.\$s; fi; done
    if [ -f /tmp/nebula_fijo.pid ]; then kill \$(cat /tmp/nebula_fijo.pid); fi
    sync; ls"
  echo "Instalado. Se aplica al reiniciar el Pad." ;;
quitar)
  "${SSH[@]}" "cd /etc/init.d || exit 1
    for s in $SERVICIOS; do if [ -f off.\$s ]; then mv off.\$s \$s; fi; done
    if [ -f S99nebula ]; then sh S99nebula stop; rm S99nebula; fi
    rm -rf /usr/data/nebula; sync; ls"
  echo "Quitado. Reiniciá el Pad para volver a Creality." ;;
*) sed -n '2,6p' "$0"; exit 1 ;;
esac
