<p>
  <a href="README.md"><img src="imagenes/en-on.svg" alt="English" height="38"></a>
  <a href="README.es.md"><img src="imagenes/es-off.svg" alt="Español" height="38"></a>
</p>

# Nebula Pad as a PC dashboard

Turns an unused **Creality Nebula Pad** into a touch dashboard for a Linux PC, with a desktop app to configure it. You don't need a 3D printer.

![The twelve layouts](imagenes/formatos-en.png)

> The dashboard and the app are available in English and Spanish. Terminal messages and code comments are only in Spanish.

## What it shows

- **Computer:** CPU, graphics card, memory, temperatures, power, fans, network, disks and upcoming calendar events.
- **AI tools:** how much of your Claude, Codex and Antigravity quotas you have used.
- **Printers:** up to two Bambu Lab printers over the local network, with a picture of the part, live camera, light, and a pause button that asks for confirmation.
- **Programs**, **Clock** with forecast, **Music** with volume, microphone and audio output, and **Pomodoro**.
- **Buttons:** up to twelve, to open programs, perform PC actions (lock, suspend, screenshot…), run commands or call a webhook.
- **Alerts:** from AI tools, printers, calendar, Pomodoro, your own scripts and, optionally, desktop notifications.
- **Game:** FPS and graphics card usage, only while you play (needs Steam and MangoHud).

When the PC is off, the Pad becomes a clock with weather and can wake the PC over the network (Wake-on-LAN, if the PC has it enabled). It dims itself at night.

## The app

![The app](imagenes/app-en.jpg)

Choose the language, colors, layout, screens and their order, stats, buttons, brightness, city, alerts and calendar. It previews the result before you apply it. The first time, it uses Spanish if your PC does, and English otherwise. It is written in Rust with [Tauri](https://tauri.app), and the program is under 6 MB.

## Before you start

This changes how the Pad boots, and things can go wrong. Use it at your own risk.

- Tested on **a single setup**: one Nebula Pad with a PC running Ubuntu 26.04, GNOME and an AMD graphics card. The code also reads NVIDIA and Intel cards, but it hasn't been tested with them.
- With recent firmware, Bambu Lab printers may reject the pause and light commands unless their [Developer Mode](https://wiki.bambulab.com/en/knowledge-sharing/enable-developer-mode) is on, which disconnects them from the cloud.
- The installer doesn't touch the firmware, the WiFi settings or the emergency factory reset. It renames Creality's services in `/etc/init.d` with an `off.` prefix, and `quitar` (remove) puts them back.
- While it is installed, the Pad **can't control Creality printers**.

## Installation

1. Install the requirements on the PC:

   ```bash
   sudo apt install python3-pil python3-psutil python3-gi openssh-client wireplumber fonts-ubuntu fonts-liberation-sans-narrow
   ```

2. Enable the root account in the Pad's settings and give it a dedicated SSH key:

   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/nebula_pad -N ""
   ssh-copy-id -i ~/.ssh/nebula_pad.pub root@PAD_IP
   ```

3. Set the Pad's IP address (`PAD`) and your city (`CIUDAD`, `LAT`, `LON`):

   ```bash
   cp nebula_local.ejemplo.py nebula_local.py
   nano nebula_local.py
   ```

4. Try it without installing anything. Press Ctrl+C to close it and return to Creality's interface:

   ```bash
   python3 nebula_panel.py
   ```

5. If you like it, install it on the Pad (it takes effect after you restart the Pad) and make it start with the PC:

   ```bash
   bash nebula_instalar.sh instalar
   bash nebula_inicio.sh activar
   ```

6. Build the app. It is added to the applications menu and the desktop:

   ```bash
   sudo apt install cargo libwebkit2gtk-4.1-dev librsvg2-dev
   bash app/compilar.sh
   ```

### Optional

| To | Command |
|---|---|
| Connect Bambu Lab printers | `python3 nebula_impresoras.py` |
| Show FPS in Steam games | `bash nebula_juegos.sh activar` |
| Get a notice when Claude or Codex asks for permission | `python3 nebula_avisos.py activar` |
| Show an alert from a script | `python3 nebula_avisar.py "Title" "Text"` |
| Go back to Creality's interface | `bash nebula_instalar.sh quitar` |

If a native Linux game doesn't show its FPS (Kerbal Space Program, for example), it probably uses OpenGL. In Steam, open that game's **Properties → General → Launch Options** and enter `mangohud %command%`.

## Using the Pad

- Tap to go to the next screen. Swipe sideways to go forward or back.
- Swipe up or down to change the brightness. Swiping from the top edge all the way to the bottom turns the screen off; tap to turn it on.
- Hold the top-right button for almost a second to rotate the image 180°.
- Hold your finger on the screen for three seconds to restart the dashboard.

## Privacy

- Printer access codes are stored in `~/.config/nebula`, in a file only your user can read. Each code is sent only to its own printer.
- To show quotas, the dashboard reads the sessions that Claude Code and Antigravity already have open on the PC. It doesn't store them or send them to the Pad, and each one goes only to its own service. These are undocumented requests, so they may stop working.
- Weather comes from [Open-Meteo](https://open-meteo.com), which receives the coordinates you set and any city name you search for.
- The calendar is read from `.ics` files on the PC, including GNOME's, without using the internet. Desktop notifications are off by default; if you turn them on, their text is shown on the Pad.
- Button commands and webhook addresses are stored unencrypted in `~/.config/nebula/panel.json`.

## How it works

The PC draws each screen and sends it through an SSH tunnel. A small Python program on the Pad displays it, sends taps back, and runs the clock when the PC is away.

## License

[MIT](LICENSE). This is an independent project, not affiliated with Creality, Bambu Lab, Anthropic, OpenAI or Google.
