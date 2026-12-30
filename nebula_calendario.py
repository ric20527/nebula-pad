"""Lectura local de calendarios .ics (Evolution/GNOME Calendar o archivo/carpeta propia).

No depende de librerías externas ni de internet: lee archivos .ics locales en segundo plano.
"""
import glob, os, re, threading, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None

EVOLUTION = Path.home() / ".local/share/evolution/calendar"
ANTICIPO = 300  # avisar 5 minutos antes del evento


def _desdoblar(texto):
    """Une renglones continuados según RFC 5545."""
    return re.sub(r"\r?\n[ \t]", "", texto.replace("\r\n", "\n"))


def _parsear_fecha(valor, params):
    """Devuelve (timestamp, todo_el_dia) o (None, False)."""
    valor = valor.strip()
    tzid = None
    for p in params:
        if p.upper().startswith("TZID="):
            tzid = p.split("=", 1)[1].strip('"')
    if re.fullmatch(r"\d{8}", valor):
        dt = datetime.strptime(valor, "%Y%m%d")
        return dt.timestamp(), True
    m = re.fullmatch(r"(\d{8}T\d{6})(Z)?", valor)
    if not m:
        return None, False
    dt = datetime.strptime(m.group(1), "%Y%m%dT%H%M%S")
    if m.group(2):
        dt = dt.replace(tzinfo=timezone.utc).astimezone()
        return dt.timestamp(), False
    if tzid and ZoneInfo:
        try:
            dt = dt.replace(tzinfo=ZoneInfo(tzid)).astimezone()
            return dt.timestamp(), False
        except Exception:
            pass
    return dt.timestamp(), False


def _texto_ics(s):
    return s.replace("\\n", " ").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\").strip()


def _leer_ics(ruta, ahora, limite):
    try:
        texto = _desdoblar(Path(ruta).read_text(errors="replace"))
    except OSError:
        return []
    eventos = []
    bloque = None
    for linea in texto.splitlines():
        if linea == "BEGIN:VEVENT":
            bloque = {}
        elif linea == "END:VEVENT" and bloque is not None:
            _agregar_evento(bloque, ahora, limite, eventos)
            bloque = None
        elif bloque is not None and ":" in linea:
            clave, val = linea.split(":", 1)
            partes = clave.split(";")
            nombre = partes[0].upper()
            if nombre in ("SUMMARY", "DTSTART", "DTEND", "RRULE", "STATUS", "UID"):
                bloque[nombre] = (val, partes[1:])
    return eventos


def _agregar_evento(b, ahora, limite, salida):
    if "DTSTART" not in b or "SUMMARY" not in b:
        return
    if b.get("STATUS", ("",))[0].strip().upper() == "CANCELLED":
        return
    inicio, todo_dia = _parsear_fecha(*b["DTSTART"])
    if inicio is None:
        return
    fin = None
    if "DTEND" in b:
        fin, _ = _parsear_fecha(*b["DTEND"])
    dur = max(0, (fin - inicio)) if fin and fin > inicio else (86400 if todo_dia else 3600)
    titulo = _texto_ics(b["SUMMARY"][0])
    if not titulo:
        return
    uid = b.get("UID", (f"{titulo}@{inicio}",))[0]
    rrule = b.get("RRULE", ("",))[0].upper()
    if not rrule:
        if inicio + dur >= ahora and inicio <= limite:
            salida.append(dict(uid=uid, inicio=inicio, fin=inicio + dur, titulo=titulo, todo_dia=todo_dia))
        return
    # Recurrencia básica (DAILY / WEEKLY) para reuniones periódicas
    reglas = dict(p.split("=", 1) for p in rrule.split(";") if "=" in p)
    freq = reglas.get("FREQ")
    if freq not in ("DAILY", "WEEKLY"):
        if inicio + dur >= ahora and inicio <= limite:
            salida.append(dict(uid=uid, inicio=inicio, fin=inicio + dur, titulo=titulo, todo_dia=todo_dia))
        return
    paso = timedelta(days=int(reglas.get("INTERVAL", "1") or 1) * (7 if freq == "WEEKLY" else 1))
    hasta = limite
    if "UNTIL" in reglas:
        u, _ = _parsear_fecha(reglas["UNTIL"], [])
        if u:
            hasta = min(hasta, u)
    dt = datetime.fromtimestamp(inicio)
    # Avanzar rápido si empezó hace mucho
    if dt.timestamp() + dur < ahora:
        dias_paso = paso.days
        salto = max(0, int((ahora - dur - dt.timestamp()) // (dias_paso * 86400)))
        dt += timedelta(days=salto * dias_paso)
    for _ in range(16):
        ts = dt.timestamp()
        if ts > hasta:
            break
        if ts + dur >= ahora and ts <= limite:
            salida.append(dict(uid=f"{uid}#{int(ts)}", inicio=ts, fin=ts + dur, titulo=titulo, todo_dia=todo_dia))
        dt += paso


def descubrir_archivos(ruta_cfg=""):
    """Archivos .ics configurados + calendarios locales de GNOME/Evolution."""
    rutas = []
    if ruta_cfg:
        p = Path(os.path.expanduser(ruta_cfg))
        if p.is_file():
            rutas.append(p)
        elif p.is_dir():
            rutas.extend(sorted(p.glob("*.ics")))
    if EVOLUTION.is_dir():
        for r in sorted(glob.glob(str(EVOLUTION / "*" / "calendar.ics"))):
            p = Path(r)
            if p not in rutas:
                rutas.append(p)
    return rutas


class Calendario:
    """Lee eventos locales cada 2 minutos y avisa 5 min antes de una reunión."""

    def __init__(self, ruta_cfg="", avisar=None):
        self._ruta = ruta_cfg
        self.avisar = avisar
        self._eventos = []
        self._avisados = set()
        self._evento = threading.Event()
        threading.Thread(target=self._bucle, daemon=True).start()

    def configurar(self, ruta_cfg):
        ruta_cfg = (ruta_cfg or "").strip()
        if ruta_cfg != self._ruta:
            self._ruta = ruta_cfg
            self._evento.set()

    def _bucle(self):
        while True:
            self._evento.clear()
            try:
                ahora = time.time()
                limite = ahora + 7 * 86400
                todos = []
                for r in descubrir_archivos(self._ruta):
                    todos.extend(_leer_ics(r, ahora, limite))
                todos.sort(key=lambda e: (e["inicio"], e["titulo"]))
                self._eventos = todos
                if self.avisar:
                    for e in todos:
                        falta = e["inicio"] - ahora
                        if not e["todo_dia"] and 0 < falta <= ANTICIPO and e["uid"] not in self._avisados:
                            self._avisados.add(e["uid"])
                            self.avisar(e)
            except Exception as e:
                print("calendario:", e, flush=True)
            self._evento.wait(60)

    def proximos(self, n=3):
        ahora = time.time()
        return [e for e in self._eventos if e["fin"] >= ahora][:n]

    def proximo(self):
        p = self.proximos(1)
        return p[0] if p else None
