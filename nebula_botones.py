"""Botones del Pad que abren programas en la PC.

Cuáles son se elige en la app Nebula; cada uno es un acceso (archivo .desktop) y el texto que se ve.
"""
import glob, os, re, shlex, subprocess, threading, time
from functools import lru_cache
from pathlib import Path

from PIL import Image

ACCESOS = (Path.home() / ".local/share/applications", Path("/usr/local/share/applications"), Path("/usr/share/applications"),
           Path("/var/lib/flatpak/exports/share/applications"), Path("/var/lib/snapd/desktop/applications"))
ICONOS = (Path.home() / ".local/share/icons/hicolor", Path("/usr/share/icons/hicolor"))
ESPERA = 4  # segundos en los que el botón queda marcado y no repite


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


class Botones:
    def __init__(self):
        self.marca = {}  # archivo -> (hasta cuándo, texto)

    def estado(self, archivo):
        hasta, texto = self.marca.get(archivo, (0, ""))
        return texto if time.monotonic() < hasta else ""

    def abrir(self, archivo):
        if self.estado(archivo):
            return  # recién tocado
        self.marca[archivo] = (time.monotonic() + ESPERA, "abriendo")
        threading.Thread(target=self._abrir, args=(archivo,), daemon=True).start()

    def _abrir(self, archivo):
        try:
            a = acceso(archivo)
            if not a:
                raise OSError("no está instalado")
            # como servicio aparte: si el panel se reinicia, el programa sigue abierto
            r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "-p", "Type=exec", "-p", "KillMode=process",
                                f"--working-directory={a.get('Path') or os.path.expanduser('~')}", "--", *orden(a)],
                               capture_output=True, text=True, timeout=15)
            if r.returncode:
                raise OSError(r.stderr.strip()[:200])
        except (OSError, KeyError, ValueError, subprocess.SubprocessError) as e:
            print(f"no pude abrir {archivo}: {e}", flush=True)
            self.marca[archivo] = (time.monotonic() + ESPERA, "no se pudo abrir")
