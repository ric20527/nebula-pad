"""Datos del juego abierto, leídos del registro que MangoHud escribe cuadro por cuadro.

MangoHud solo se carga en lo que se abre desde Steam (ver nebula_juegos.sh). Acá no se toca el juego.
"""
import os, re, time
from collections import deque
from pathlib import Path

import psutil

CARPETA = Path.home() / ".cache/nebula/juego"
STEAM = [Path.home() / p for p in (".local/share/Steam", ".steam/steam", ".steam/debian-installation")]
QUIETO, VIEJO = 3, 600  # segundos sin cuadros: en pausa / registro abandonado
VENTANA = 30  # segundos que se miran para el "1% más lento"
GIB = 1024 ** 3


def _dueno(ruta):
    """Proceso que tiene abierto el registro, o None."""
    for p in Path("/proc").glob("[0-9]*"):
        try:
            for fd in os.scandir(p / "fd"):
                if os.readlink(fd.path) == str(ruta):
                    return psutil.Process(int(p.name))
        except (OSError, psutil.Error):
            continue
    return None


def _nombre(proceso, ruta):
    """Nombre que le da Steam; si no se sabe, el del programa."""
    try:
        numero = proceso.environ().get("SteamAppId", "")
    except (AttributeError, OSError, psutil.Error):
        numero = ""
    if numero.isdigit() and numero != "0":
        for base in STEAM:
            carpetas = {base}
            try:
                carpetas |= {Path(c) for c in re.findall(r'"path"\s+"([^"]+)"', (base / "steamapps/libraryfolders.vdf").read_text())}
            except OSError:
                pass
            for c in carpetas:
                try:
                    m = re.search(r'"name"\s+"([^"]+)"', (c / f"steamapps/appmanifest_{numero}.acf").read_text())
                except OSError:
                    continue
                if m:
                    return m[1].replace("™", "").replace("®", "").strip()
    return re.sub(r"_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d$", "", ruta.stem).removesuffix(".exe")


class Juego:
    def __init__(self, carpeta=CARPETA):
        self.carpeta = carpeta
        self.ruta = None
        self.datos = None
        carpeta.mkdir(parents=True, exist_ok=True)
        self._limpiar()

    def _limpiar(self):
        """Borra registros de partidas terminadas; pueden pesar bastante."""
        for r in self.carpeta.glob("*.csv"):
            try:
                if r != self.ruta and time.time() - r.stat().st_mtime > VIEJO:
                    r.unlink()
            except OSError:
                pass

    def _buscar(self):
        """El registro que está creciendo ahora."""
        mejor = None
        for r in self.carpeta.glob("*.csv"):
            try:
                m = r.stat().st_mtime
            except OSError:
                continue
            if not r.stem.endswith("_summary") and time.time() - m < QUIETO and (not mejor or m > mejor[0]):
                mejor = (m, r)
        return mejor and mejor[1]

    def _abrir(self, ruta):
        self.ruta, self.pos, self.resto, self.columnas = ruta, 0, b"", None
        self.proceso, self.inicio = _dueno(ruta), time.time()
        self.nombre = _nombre(self.proceso, ruta)
        self.cuadros = deque()  # (momento del registro en s, ms)
        self.ultima, self.llego = {}, time.monotonic()
        self.hist = deque([0] * 60, maxlen=60)
        try:
            self.inicio = self.proceso.create_time()
        except (AttributeError, psutil.Error):
            pass

    def _vive(self):
        if self.proceso:
            try:
                return self.proceso.is_running() and self.proceso.status() != psutil.STATUS_ZOMBIE
            except psutil.Error:
                return False
        return time.monotonic() - self.llego < 15

    def _cerrar(self):
        """Terminó: su registro ya no sirve."""
        for r in (self.ruta, self.ruta.with_name(self.ruta.stem + "_summary.csv")):
            r.unlink(missing_ok=True)
        self.ruta = self.datos = None
        self._limpiar()

    def _leer(self):
        with open(self.ruta, "rb") as f:
            if self.pos == 0:  # si el panel abrió con el juego empezado, alcanza con el final
                largo = os.fstat(f.fileno()).st_size
                cabeza = f.read(4096).split(b"\n")
                titulos = next((c for c in cabeza[:-1] if c.startswith(b"fps,")), None)
                if titulos is None:
                    return
                self.columnas = titulos.decode().split(",")
                self.pos = max(f.seek(0) + sum(len(c) + 1 for c in cabeza[:cabeza.index(titulos) + 1]), largo - 2_000_000)
            f.seek(self.pos)
            nuevo = f.read()
        self.pos += len(nuevo)
        *lineas, self.resto = (self.resto + nuevo).split(b"\n")
        for linea in lineas:
            try:
                v = dict(zip(self.columnas, map(float, linea.split(b",")), strict=True))
            except ValueError:  # línea cortada
                continue
            self.cuadros.append((v["elapsed"] / 1e9, v["frametime"]))
            self.ultima, self.llego = v, time.monotonic()
        while self.cuadros and self.cuadros[-1][0] - self.cuadros[0][0] > VENTANA:
            self.cuadros.popleft()

    def tomar(self):
        """Estado del juego, o None si no hay ninguno. Se llama una vez por segundo."""
        try:
            if self.ruta and not self._vive():
                self._cerrar()
            if not self.ruta or time.monotonic() - self.llego > QUIETO:
                otra = self._buscar()  # el juego puede haber abierto otro registro
                if otra and otra != self.ruta:
                    self._abrir(otra)
            if not self.ruta:
                return None
            self._leer()
        except OSError:
            self.ruta = self.datos = None
            return None
        if not self.cuadros:
            return self.datos
        quieto = time.monotonic() - self.llego > QUIETO
        fin = self.cuadros[-1][0]
        reciente = [ms for t, ms in self.cuadros if fin - t < 1]
        orden = sorted(ms for _, ms in self.cuadros)
        lento = orden[min(len(orden) - 1, int(len(orden) * .99))]
        fps = 0 if quieto else 1000 * len(reciente) / max(sum(reciente), .001)
        self.hist.append(fps)
        try:
            ram = self.proceso.memory_info().rss
        except (AttributeError, psutil.Error):
            ram = None
        u = self.ultima
        self.datos = dict(nombre=self.nombre, desde=self.inicio, fps=None if quieto else fps, ms=sum(reciente) / len(reciente),
                          bajo=1000 / max(lento, .001), hist=list(self.hist), ram=ram,
                          gpu_w=u.get("gpu_power"), gpu_mhz=u.get("gpu_core_clock"), cpu_mhz=u.get("cpu_mhz"))
        return self.datos
