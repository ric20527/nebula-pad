"""Botones del Pad tipo Stream Deck: abren programas (.desktop), acciones del sistema, comandos o webhooks.

Cuáles son se elige en la app Nebula; admite hasta 12 botones (2 hojas de 6).
"""
import glob, os, re, shlex, shutil, subprocess, threading, time, urllib.request
from functools import lru_cache
from pathlib import Path

from PIL import Image

ACCESOS = (Path.home() / ".local/share/applications", Path("/usr/local/share/applications"), Path("/usr/share/applications"),
           Path("/var/lib/flatpak/exports/share/applications"), Path("/var/lib/snapd/desktop/applications"))
ICONOS = (Path.home() / ".local/share/icons/hicolor", Path("/usr/share/icons/hicolor"))
ESPERA = 3  # segundos en los que el botón queda marcado y no repite


def acceso(archivo):
    """{Exec, Icon…} de la parte principal del acceso, o None si el programa no está."""
    for c in ACCESOS:
        try:
            texto = (c / archivo).read_text(errors="replace")
        except OSError:
            continue
        parte = re.search(r"^\[Desktop Entry\]\s*$(.*?)(?=^\[|\Z)", texto, re.S | re.M)
        if parte:
            return dict(re.findall(r"^(\w+)\s*=\s*(.*?)\s*$", parte[1], re.M))
    return None


def orden(a):
    """La orden del acceso, sin los huecos para archivos (%U, %F…)."""
    return [p.replace("%%", "%") for p in shlex.split(a["Exec"]) if not re.fullmatch(r"%[a-zA-Z]", p)]


@lru_cache(None)
def icono(archivo, lado):
    """Ícono del programa a ese tamaño, o None."""
    n = (acceso(archivo) or {}).get("Icon", "")
    if not n:
        return None
    hay = [n] if n.startswith("/") else [r for c in ICONOS for r in glob.glob(f"{glob.escape(str(c))}/*/apps/{glob.escape(n)}.png")] + \
        [f"/usr/share/pixmaps/{n}.png"]
    mejor = None
    for r in hay:
        try:
            im = Image.open(r)
            if not mejor or im.width > mejor.width:
                mejor = im
        except (OSError, ValueError):
            continue
    if not mejor and not n.startswith("/"):
        for r in (x for c in ICONOS for x in glob.glob(f"{glob.escape(str(c))}/scalable/apps/{glob.escape(n)}.svg")):
            try:  # dibujo vectorial
                import gi
                gi.require_version("GdkPixbuf", "2.0")
                from gi.repository import GdkPixbuf
                p = GdkPixbuf.Pixbuf.new_from_file_at_size(r, lado, lado)
                mejor = Image.frombytes("RGBA" if p.get_has_alpha() else "RGB", (p.get_width(), p.get_height()), p.get_pixels(),
                                        "raw", "RGBA" if p.get_has_alpha() else "RGB", p.get_rowstride())
                break
            except Exception:  # sin soporte para SVG queda la inicial
                continue
    try:
        return mejor and mejor.convert("RGBA").resize((lado, lado), Image.LANCZOS)
    except OSError:
        return None


def _gsettings_get(esquema, clave):
    try:
        return subprocess.check_output(["gsettings", "get", esquema, clave], text=True, timeout=2).strip()
    except (OSError, subprocess.SubprocessError):
        return ""


class Botones:
    def __init__(self, musica=None):
        self.musica = musica
        self.hoja = 0
        self.marca = {}  # clave -> (hasta cuándo, texto)
        self._sys_cache = {}
        self._sys_t = 0

    @staticmethod
    def clave(boton):
        tipo = boton.get("tipo", "app")
        if tipo == "app":
            return f"app:{boton.get('acceso', '')}"
        if tipo == "accion":
            return f"accion:{boton.get('accion', '')}"
        if tipo == "comando":
            return f"cmd:{boton.get('comando', '')}"
        return f"web:{boton.get('url', '')}"

    def estado(self, boton):
        k = boton if isinstance(boton, str) else self.clave(boton)
        hasta, texto = self.marca.get(k, (0, ""))
        return texto if time.monotonic() < hasta else ""

    def _refrescar_sys(self):
        ahora = time.monotonic()
        if ahora - self._sys_t < 3:
            return
        self._sys_t = ahora
        dnd = _gsettings_get("org.gnome.desktop.notifications", "show-banners")
        tema = _gsettings_get("org.gnome.desktop.interface", "color-scheme")
        self._sys_cache = dict(
            nomolestar=(dnd == "false") if dnd else None,
            tema_oscuro=("dark" in tema) if tema else None,
        )

    def estado_vivo(self, boton):
        """(activo_bool, etiqueta_corta) para botones con estado en tiempo real."""
        if not isinstance(boton, dict) or boton.get("tipo") != "accion":
            return False, ""
        act = boton.get("accion")
        if act == "micro" and self.musica:
            m = self.musica.ver()
            if m.get("mic_mudo") is not None:
                return bool(m["mic_mudo"]), ("Mic. mudo" if m["mic_mudo"] else "")
        elif act == "salida" and self.musica:
            m = self.musica.ver()
            return False, m.get("salida", "")
        elif act == "nomolestar":
            self._refrescar_sys()
            v = self._sys_cache.get("nomolestar")
            if v is not None:
                return v, ("activo" if v else "")
        elif act == "tema_pc":
            self._refrescar_sys()
            v = self._sys_cache.get("tema_oscuro")
            if v is not None:
                return v, ("oscuro" if v else "claro")
        return False, ""

    def abrir(self, boton):
        """Ejecuta un botón (dict o nombre .desktop por compatibilidad)."""
        if isinstance(boton, str):
            boton = dict(tipo="app", acceso=boton, nombre=boton)
        k = self.clave(boton)
        tipo = boton.get("tipo", "app")
        if tipo == "accion" and boton.get("accion") in ("micro", "salida"):
            # Respuesta instantánea sin bloqueo de 3s para controles de audio
            threading.Thread(target=self._ejecutar, args=(boton, k), daemon=True).start()
            return
        if self.estado(k):
            return  # recién tocado
        etiqueta = {"app": "abriendo", "comando": "ejecutando", "webhook": "enviado", "accion": "ejecutando"}.get(tipo, "abriendo")
        self.marca[k] = (time.monotonic() + ESPERA, etiqueta)
        threading.Thread(target=self._ejecutar, args=(boton, k), daemon=True).start()

    def _ejecutar(self, boton, k):
        tipo = boton.get("tipo", "app")
        try:
            if tipo == "app":
                self._abrir_app(boton["acceso"])
            elif tipo == "accion":
                self._accion(boton["accion"])
                self._sys_t = 0
            elif tipo == "comando":
                r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "-p", "Type=exec", "-p", "KillMode=process",
                                    f"--working-directory={os.path.expanduser('~')}", "--", "sh", "-c", boton["comando"]],
                                   capture_output=True, text=True, timeout=15)
                if r.returncode:
                    raise OSError(r.stderr.strip()[:200])
            elif tipo == "webhook":
                req = urllib.request.Request(boton["url"], method=boton.get("metodo", "POST"))
                with urllib.request.urlopen(req, timeout=8) as resp:
                    if resp.status >= 400:
                        raise OSError(f"HTTP {resp.status}")
                self.marca[k] = (time.monotonic() + 2, "listo!")
        except Exception as e:
            print(f"botón {k}: {e}", flush=True)
            self.marca[k] = (time.monotonic() + ESPERA, "no se pudo abrir" if tipo == "app" else "falló")

    def _abrir_app(self, archivo):
        a = acceso(archivo)
        if not a:
            raise OSError("no está instalado")
        r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "-p", "Type=exec", "-p", "KillMode=process",
                            f"--working-directory={a.get('Path') or os.path.expanduser('~')}", "--", *orden(a)],
                           capture_output=True, text=True, timeout=15)
        if r.returncode:
            raise OSError(r.stderr.strip()[:200])

    def _accion(self, act):
        if act == "micro":
            if self.musica:
                self.musica.hacer("micro")
            else:
                subprocess.run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"], check=True, timeout=3)
        elif act == "salida":
            if self.musica:
                self.musica.hacer("salida")
        elif act == "bloquear":
            if shutil.which("loginctl"):
                subprocess.run(["loginctl", "lock-session"], timeout=5)
            elif shutil.which("xdg-screensaver"):
                subprocess.run(["xdg-screensaver", "lock"], timeout=5)
        elif act == "suspender":
            subprocess.run(["systemctl", "suspend"], timeout=5)
        elif act == "captura":
            if shutil.which("gdbus"):
                r = subprocess.run(["gdbus", "call", "--session", "--dest", "org.gnome.Shell.Screenshot",
                                    "--object-path", "/org/gnome/Shell/Screenshot",
                                    "--method", "org.gnome.Shell.Screenshot.InteractiveScreenshot"],
                                   capture_output=True, timeout=5)
                if r.returncode == 0:
                    return
            if shutil.which("gnome-screenshot"):
                subprocess.Popen(["gnome-screenshot", "-i"])
            elif shutil.which("spectacle"):
                subprocess.Popen(["spectacle"])
        elif act == "nomolestar":
            actual = _gsettings_get("org.gnome.desktop.notifications", "show-banners")
            nuevo = "true" if actual == "false" else "false"
            subprocess.run(["gsettings", "set", "org.gnome.desktop.notifications", "show-banners", nuevo], check=True, timeout=3)
        elif act == "tema_pc":
            actual = _gsettings_get("org.gnome.desktop.interface", "color-scheme")
            nuevo = "'default'" if "dark" in actual else "'prefer-dark'"
            subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", nuevo], check=True, timeout=3)
