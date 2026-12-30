"""Lo que suena en la PC (cualquier programa que use MPRIS: navegador, VLC, Spotify…), volumen, micrófono y salidas de audio.

Todo pasa en un hilo aparte: el panel nunca espera a un reproductor trabado.
"""
import io, queue, re, stat, subprocess, threading, time, urllib.parse, urllib.request
from pathlib import Path

from gi.repository import Gio, GLib
from PIL import Image

BASE, RUTA = "org.mpris.MediaPlayer2", "/org/mpris/MediaPlayer2"
PASO, TOPE = 1.15, 100  # cada toque cambia lo mismo al oído (3,6 dB): de a poco si está bajo, más si está alto
SALIDA = "@DEFAULT_AUDIO_SINK@"
MICRO = "@DEFAULT_AUDIO_SOURCE@"
TAPAS = "https://i.scdn.co/"  # la única dirección de internet permitida: tapas de Spotify


def siguiente(v, que):
    """Volumen después de un toque en + o en -."""
    if que == "mas":
        return min(TOPE, max(v + 1, round(v * PASO)))
    return max(0, min(v - 1, round(v / PASO)))


def nombre_corto_salida(nombre):
    """Resume un nombre largo de PipeWire/ALSA para que entre en el Pad."""
    n = nombre.strip()
    bajo = n.lower()
    if "bluetooth" in bajo or "bluez" in bajo or "buds" in bajo or "airpods" in bajo or "wh-" in bajo:
        return "Bluetooth"
    if "headset" in bajo or "headphone" in bajo or "auricular" in bajo:
        return "Auriculares"
    if "hdmi" in bajo or "displayport" in bajo or "navi" in bajo:
        return "HDMI"
    if "usb" in bajo:
        return "USB"
    if "analógico" in bajo or "analog" in bajo:
        return "Analógico"
    for quitar in ("Audio Controller", "Controller", "Estéreo digital", "Estéreo analógico", "Digital Stereo", "Analog Stereo", "Stereo"):
        n = n.replace(quitar, "")
    n = re.sub(r"\s+", " ", n).strip(" -()")
    return n[:16] or nombre[:16]


def listar_salidas():
    """Lista [(id, nombre_corto, activa)] de salidas de audio en WirePlumber."""
    try:
        out = subprocess.run(["wpctl", "status"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    salidas, en_audio, en_sinks = [], False, False
    for linea in out.splitlines():
        if linea.startswith("Audio"):
            en_audio = True
            continue
        if en_audio and linea and not linea[0].isspace() and not linea.startswith(("├", "└", "│")):
            break
        if not en_audio:
            continue
        if "Sinks:" in linea:
            en_sinks = True
            continue
        if en_sinks:
            if any(k in linea for k in ("Sources:", "Filters:", "Streams:", "Devices:")):
                break
            m = re.search(r"(\*)?\s+(\d+)\.\s+(.+?)(?:\s+\[vol:.*)?$", linea)
            if m:
                salidas.append((m.group(2), nombre_corto_salida(m.group(3)), bool(m.group(1))))
    return salidas


def leer_tapa(url):
    """Imagen de la tapa, o None."""
    try:
        if url.startswith("file://"):
            r = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path))
            e = r.stat()
            if not stat.S_ISREG(e.st_mode) or e.st_size > 10_000_000:
                return None
            b = r.read_bytes()
        elif url.startswith(TAPAS):
            with urllib.request.urlopen(url, timeout=6) as f:
                b = f.read(5_000_000)
        else:
            return None
        im = Image.open(io.BytesIO(b))
        if im.width * im.height > 30_000_000:
            return None
        im = im.convert("RGB")
        lado = min(im.size)
        x, y = (im.width - lado) // 2, (im.height - lado) // 2
        return im.crop((x, y, x + lado, y + lado)).resize((440, 440), Image.LANCZOS)
    except Exception:  # sin tapa el resto sigue igual
        return None


class Musica:
    def __init__(self):
        self.datos = dict(suena=False, titulo="", artista="", programa="", pos=None, largo=None, ant=False, sig=False, pausa=False,
                          tapa=None, volumen=None, mudo=False, mic_mudo=None, salida="", salidas=0, reproductores=0, medido=0)
        self._pedidos, self._visto = queue.Queue(), 0
        self._nombre = self._elegido = self._url = self._tapa = None
        self._lista_reprod = []
        self._lista_salidas = []
        self._salidas_t = 0
        threading.Thread(target=self._bucle, daemon=True).start()

    def ver(self):
        """Lo último que se supo. Mientras alguien mira, se actualiza cada segundo."""
        dormido = time.monotonic() - self._visto > 3
        self._visto = time.monotonic()
        if dormido:
            self._pedidos.put(None)
        d = dict(self.datos)
        if d["suena"] and d["pos"] is not None:
            d["pos"] += time.monotonic() - d["medido"]
            if d["largo"]:
                d["pos"] = min(d["pos"], d["largo"])
        return d

    def hacer(self, que):
        """que: ant, pausa, sig, mudo, mas, menos, micro, salida, reproductor. Se muestra enseguida y se confirma después."""
        d = dict(self.datos)
        if que == "pausa":
            if not d["pausa"]:
                return
            d.update(pos=self.ver()["pos"], medido=time.monotonic(), suena=not d["suena"])
        elif que == "mudo":
            d["mudo"] = not d["mudo"]
        elif que == "micro":
            if d["mic_mudo"] is not None:
                d["mic_mudo"] = not d["mic_mudo"]
        elif que in ("mas", "menos") and d["volumen"] is not None:
            d["volumen"] = siguiente(d["volumen"], que)
        elif que in ("ant", "sig") and not d[que]:
            return
        elif que == "reproductor" and len(self._lista_reprod) < 2:
            return
        self.datos = d
        self._pedidos.put(que)

    # --- hilo ---
    def _bucle(self):
        bus = None
        while True:
            try:
                que = self._pedidos.get(timeout=1 if time.monotonic() - self._visto < 3 else 10)
            except queue.Empty:
                que = None
            try:
                if bus is None or bus.is_closed():
                    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
                    bus.set_exit_on_close(False)
                if que:
                    self._mandar(bus, que)
                    if que in ("ant", "pausa", "sig", "reproductor"):
                        time.sleep(0.2)  # el reproductor tarda en avisar el cambio
                if self._pedidos.empty():  # si hay más toques, primero esos
                    self._leer(bus)
            except Exception as e:
                print("música:", type(e).__name__, e, flush=True)
                time.sleep(2)

    def _llamar(self, bus, nombre, interfaz, metodo, args=None):
        r = bus.call_sync(nombre, RUTA, interfaz, metodo, args, None, Gio.DBusCallFlags.NO_AUTO_START, 1500, None)
        return r.unpack()

    def _mandar(self, bus, que):
        if que in ("mas", "menos"):
            v = self._volumen(SALIDA)[0]  # el real, por si se cambió desde la PC
            if v is not None and (v < TOPE or que == "menos"):
                subprocess.run(["wpctl", "set-volume", "-l", str(TOPE / 100), SALIDA, f"{siguiente(v, que)}%"], timeout=3)
        elif que == "mudo":
            subprocess.run(["wpctl", "set-mute", SALIDA, "toggle"], timeout=3)
        elif que == "micro":
            subprocess.run(["wpctl", "set-mute", MICRO, "toggle"], timeout=3)
        elif que == "salida":
            salidas = listar_salidas()
            if len(salidas) >= 2:
                idx = next((i for i, s in enumerate(salidas) if s[2]), 0)
                prox = salidas[(idx + 1) % len(salidas)]
                subprocess.run(["wpctl", "set-default", prox[0]], timeout=3)
                self._salidas_t = 0
        elif que == "reproductor":
            if len(self._lista_reprod) >= 2:
                idx = self._lista_reprod.index(self._nombre) if self._nombre in self._lista_reprod else -1
                self._elegido = self._lista_reprod[(idx + 1) % len(self._lista_reprod)]
        elif self._nombre:
            try:
                self._llamar(bus, self._nombre, BASE + ".Player", {"ant": "Previous", "pausa": "PlayPause", "sig": "Next"}[que])
            except GLib.Error:
                pass  # se cerró justo

    def _volumen(self, destino=SALIDA):
        """(0 a 100 o None, silenciado)"""
        try:
            r = subprocess.run(["wpctl", "get-volume", destino], capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            return None, False
        v = re.search(r"([\d.]+)", r)
        return (round(float(v[1]) * 100) if v else None), ("MUTED" in r)

    def _leer(self, bus):
        hay = []
        for n in bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                               None, None, 0, 1500, None).unpack()[0]:
            if n.startswith(BASE + ".") and not n.endswith(".playerctld"):
                try:
                    hay.append((n, self._llamar(bus, n, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (BASE + ".Player",)))[0]))
                except GLib.Error:
                    continue
        self._lista_reprod = [x[0] for x in hay]
        if self._elegido and self._elegido not in self._lista_reprod:
            self._elegido = None
        # el elegido por el usuario; si no, el que suena; si no, el que se estaba mostrando; si no, uno en pausa
        orden = {"Playing": 0, "Paused": 2}
        hay.sort(key=lambda x: (-1 if x[0] == self._elegido else min(orden.get(x[1].get("PlaybackStatus"), 3), 1 if x[0] == self._nombre else 9)))
        d = dict(suena=False, titulo="", artista="", programa="", pos=None, largo=None, ant=False, sig=False, pausa=False, tapa=None)
        self._nombre = hay[0][0] if hay else None
        if hay:
            p = hay[0][1]
            m = p.get("Metadata") or {}
            artista = m.get("xesam:artist") or ""
            largo, pos = (v / 1e6 if isinstance(v, (int, float)) else None for v in (m.get("mpris:length"), p.get("Position")))
            if not largo or not 0 < largo < 86400:  # transmisiones en vivo
                largo = None
            try:
                programa = self._llamar(bus, self._nombre, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (BASE, "Identity")))[0]
            except GLib.Error:
                programa = self._nombre[len(BASE) + 1:].split(".")[0].capitalize()
            url = str(m.get("mpris:artUrl") or "")
            if url != self._url:
                self._url, self._tapa = url, leer_tapa(url)
            d.update(suena=p.get("PlaybackStatus") == "Playing", titulo=str(m.get("xesam:title") or ""), programa=str(programa),
                     artista=", ".join(map(str, artista)) if isinstance(artista, (list, tuple)) else str(artista),
                     largo=largo, pos=pos if largo else None, ant=bool(p.get("CanGoPrevious")), sig=bool(p.get("CanGoNext")),
                     pausa=bool(p.get("CanPause") or p.get("CanPlay")), tapa=self._tapa)
        else:
            self._url = self._tapa = None
        volumen, mudo = self._volumen(SALIDA)
        mic_v, mic_mudo = self._volumen(MICRO)
        ahora = time.monotonic()
        if ahora - self._salidas_t >= 4:
            self._lista_salidas = listar_salidas()
            self._salidas_t = ahora
        activa = next((s[1] for s in self._lista_salidas if s[2]), "")
        d.update(volumen=volumen, mudo=mudo, mic_mudo=mic_mudo if mic_v is not None else None,
                 salida=activa, salidas=len(self._lista_salidas), reproductores=len(self._lista_reprod), medido=ahora)
        if self._pedidos.empty():
            self.datos = d
