<p>
  <a href="README.md"><img src="imagenes/en-off.svg" alt="English" height="38"></a>
  <a href="README.es.md"><img src="imagenes/es-on.svg" alt="Español" height="38"></a>
</p>

# Nebula Pad como panel de PC

Convierte un **Creality Nebula Pad** sin uso en una pantalla táctil de escritorio para una PC con Linux, y suma una app para configurarla. No hace falta tener impresora.

![Los doce formatos](imagenes/formatos.png)

## Qué muestra

- **Computadora:** procesador, placa de video, memoria, temperaturas, consumo, ventiladores, red, discos y próximos eventos del calendario.
- **Mis IAs:** cuánto usaste de las cuotas de Claude, Codex y Antigravity.
- **Impresoras:** hasta dos Bambu Lab por la red local, con la imagen de la pieza, la cámara en vivo, la luz y un botón de pausa que pide confirmar.
- **Programas**, **Reloj** con pronóstico, **Música** con volumen, micrófono y salida de audio, y **Pomodoro**.
- **Botones:** hasta doce, para abrir programas, hacer acciones de la PC (bloquear, suspender, captura…), correr comandos o llamar a una dirección web.
- **Avisos:** de las IAs, las impresoras, el calendario, el Pomodoro, tus scripts y, si querés, las notificaciones del escritorio.
- **Juego:** los FPS y el uso de la placa, solo mientras jugás (con Steam y MangoHud).

Con la PC apagada, el Pad queda como reloj con clima y puede encenderla por la red (Wake-on-LAN, si la PC lo tiene activado). El brillo baja solo de noche.

## La app

![La app](imagenes/app.jpg)

Se eligen el idioma (inglés o español), los colores, el formato, las pantallas y su orden, las estadísticas, los botones, el brillo, la ciudad, los avisos y el calendario. Muestra cómo va a quedar antes de aplicarlo. La primera vez usa el español si la PC está en español; si no, el inglés. Está hecha en Rust con [Tauri](https://tauri.app) y pesa menos de 6 MB.

## Antes de empezar

Esto cambia el arranque del Pad y puede salir mal: hacelo bajo tu responsabilidad.

- Probado en **un solo equipo**: un Nebula Pad con Ubuntu 26.04, GNOME y una placa AMD. El código también lee placas NVIDIA e Intel, pero no está probado con ellas.
- Con firmware reciente, las Bambu Lab pueden rechazar la pausa y la luz si no está activado su [modo desarrollador](https://wiki.bambulab.com/en/knowledge-sharing/enable-developer-mode), que las desconecta de la nube.
- El instalador no toca el firmware, el WiFi ni el restablecimiento de emergencia. Renombra los servicios de Creality en `/etc/init.d` con `off.` adelante, y `quitar` los devuelve a su lugar.
- Mientras está instalado, el Pad **no maneja impresoras Creality**.

## Instalación

1. Instalá lo necesario en la PC:

   ```bash
   sudo apt install python3-pil python3-psutil python3-gi openssh-client wireplumber fonts-ubuntu fonts-liberation-sans-narrow
   ```

2. Activá la cuenta root en la configuración del Pad y dejale una clave SSH propia:

   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/nebula_pad -N ""
   ssh-copy-id -i ~/.ssh/nebula_pad.pub root@IP_DEL_PAD
   ```

3. Poné la IP del Pad y tu ciudad:

   ```bash
   cp nebula_local.ejemplo.py nebula_local.py
   nano nebula_local.py
   ```

4. Probá sin instalar nada. Al cerrarlo con Ctrl+C vuelve la interfaz de Creality:

   ```bash
   python3 nebula_panel.py
   ```

5. Si te gusta, instalalo en el Pad (se aplica al reiniciarlo) y hacé que se abra con la PC:

   ```bash
   bash nebula_instalar.sh instalar
   bash nebula_inicio.sh activar
   ```

6. Compilá la app. Queda en el menú y en el escritorio:

   ```bash
   sudo apt install cargo libwebkit2gtk-4.1-dev librsvg2-dev
   bash app/compilar.sh
   ```

### Opcional

| Para | Comando |
|---|---|
| Conectar impresoras Bambu Lab | `python3 nebula_impresoras.py` |
| Ver los FPS en Steam | `bash nebula_juegos.sh activar` |
| Avisos cuando Claude o Codex piden permiso | `python3 nebula_avisos.py activar` |
| Mostrar un aviso desde un script | `python3 nebula_avisar.py "Título" "Texto"` |
| Volver a la interfaz de Creality | `bash nebula_instalar.sh quitar` |

Si un juego nativo de Linux no muestra los FPS (por ejemplo, Kerbal Space Program), seguramente usa OpenGL. En Steam, abrí **Propiedades → General → Parámetros de lanzamiento** de ese juego y poné `mangohud %command%`.

## Uso del Pad

- Un toque pasa a la pantalla siguiente. Deslizar a los costados avanza o retrocede.
- Deslizar hacia arriba o abajo cambia el brillo. Deslizar desde el borde de arriba hasta el de abajo apaga la pantalla; un toque la prende.
- El botón de arriba a la derecha, apretado casi un segundo, da vuelta la imagen.
- El dedo apoyado tres segundos reinicia el panel.

## Privacidad

- Los códigos de las impresoras quedan en `~/.config/nebula`, en un archivo que solo lee tu usuario. Cada uno se envía únicamente a su impresora.
- Para ver las cuotas, el panel lee las sesiones que Claude Code y Antigravity ya tienen abiertas en la PC. No las guarda ni las manda al Pad; cada una va solo a su propio servicio. Son consultas no documentadas, así que pueden dejar de funcionar.
- El clima sale de [Open-Meteo](https://open-meteo.com), que recibe las coordenadas que pongas y el nombre de la ciudad que busques.
- El calendario se lee de archivos `.ics` de la PC, incluidos los de GNOME, sin usar internet. Las notificaciones del escritorio vienen apagadas; si las activás, su texto se ve en el Pad.
- Los comandos y las direcciones web de los botones se guardan sin cifrar en `~/.config/nebula/panel.json`.

## Cómo funciona

La PC dibuja cada pantalla y la manda por un túnel SSH. En el Pad corre un programa chico en Python que la muestra, devuelve los toques y se ocupa del reloj cuando la PC no está.

## Licencia

[MIT](LICENSE). Proyecto independiente, sin relación con Creality, Bambu Lab, Anthropic, OpenAI ni Google.
