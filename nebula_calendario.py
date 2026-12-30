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
DIAS_ICS = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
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
    bloque, bloques = None, []
    for linea in texto.splitlines():
        if linea == "BEGIN:VEVENT":
            bloque = {}
        elif linea == "END:VEVENT" and bloque is not None:
            bloques.append(bloque)
            bloque = None
        elif bloque is not None and ":" in linea:
            clave, val = linea.split(":", 1)
            partes = clave.split(";")
            nombre = partes[0].upper()
            if nombre in ("SUMMARY", "DTSTART", "DTEND", "RRULE", "STATUS", "UID", "RECURRENCE-ID"):
                bloque[nombre] = (val, partes[1:])
            elif nombre == "EXDATE":
                bloque.setdefault(nombre, []).append((val, partes[1:]))
    # una repetición cambiada de hora o cancelada viene aparte: la original de esa fecha no va
    for b in bloques:
        if "RECURRENCE-ID" in b and "UID" in b:
            for serie in bloques:
                if "RRULE" in serie and serie.get("UID", ("",))[0] == b["UID"][0]:
                    serie.setdefault("EXDATE", []).append(b["RECURRENCE-ID"])
    for b in bloques:
        try:
            _agregar_evento(b, ahora, limite, eventos)
        except (ValueError, OverflowError) as e:  # uno mal escrito no tapa a los demás
            print("calendario: evento salteado:", e, flush=True)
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
    if "RECURRENCE-ID" in b:
        uid += f"#{int(inicio)}"
    rrule = b.get("RRULE", ("",))[0].upper()
    if not rrule:
        if inicio + dur >= ahora and inicio <= limite:
            salida.append(dict(uid=uid, inicio=inicio, fin=inicio + dur, titulo=titulo, todo_dia=todo_dia))
        return
    reglas = dict(p.split("=", 1) for p in rrule.split(";") if "=" in p)
    if reglas.get("FREQ") not in ("DAILY", "WEEKLY"):
        if inicio + dur >= ahora and inicio <= limite:
            salida.append(dict(uid=uid, inicio=inicio, fin=inicio + dur, titulo=titulo, todo_dia=todo_dia))
        return
    sin_hora, exactas = _excluidas(b.get("EXDATE", ()))
    for dt in _repeticiones(datetime.fromtimestamp(inicio, _zona(*b["DTSTART"])), reglas, ahora - dur, limite):
        ts = dt.timestamp()
        if ts + dur >= ahora and ts not in exactas and dt.date() not in sin_hora:
            salida.append(dict(uid=f"{uid}#{int(ts)}", inicio=ts, fin=ts + dur, titulo=titulo, todo_dia=todo_dia))


def _zona(valor, params):
    """Zona horaria del evento; None es la de la PC. Los días de una serie se cuentan en esa zona."""
    if valor.strip().endswith("Z"):
        return timezone.utc
    for p in params:
        if p.upper().startswith("TZID=") and ZoneInfo:
            try:
                return ZoneInfo(p.split("=", 1)[1].strip('"'))
            except Exception:
                pass
    return None


def _excluidas(listas):
    """Fechas borradas de una serie: (días enteros, momentos exactos)."""
    dias, exactas = set(), set()
    for valor, params in listas:
        for v in valor.split(","):
            ts, entero = _parsear_fecha(v, params)
            if ts is not None:
                dias.add(datetime.fromtimestamp(ts).date()) if entero else exactas.add(ts)
    return dias, exactas


def _repeticiones(primero, reglas, desde, limite):
    """Fechas de una serie diaria o semanal entre desde y limite, según INTERVAL, BYDAY, COUNT y UNTIL."""
    semanal = reglas["FREQ"] == "WEEKLY"
    cada = max(1, int(reglas.get("INTERVAL") or 1))
    dias = {DIAS_ICS.index(d[-2:]) for d in reglas.get("BYDAY", "").split(",") if d[-2:] in DIAS_ICS}
    quedan = int(reglas["COUNT"]) if reglas.get("COUNT") else None
    if "UNTIL" in reglas:
        hasta, dia_entero = _parsear_fecha(reglas["UNTIL"], [])
        if hasta is not None:
            limite = min(limite, hasta + (86399 if dia_entero else 0))
    base = primero
    if semanal:
        dias = dias or {primero.weekday()}
        semana = DIAS_ICS.index(reglas["WKST"]) if reglas.get("WKST") in DIAS_ICS else 0
        base -= timedelta(days=(primero.weekday() - semana) % 7)
    paso = timedelta(days=cada * (7 if semanal else 1))
    if quedan is None:  # sin contar repeticiones se puede saltar lo viejo
        base += paso * max(0, int((desde - base.timestamp()) // paso.total_seconds()) - 1)
    while base.timestamp() <= limite:
        for n in range(7 if semanal else 1):
            dt = base + timedelta(days=n)
            if dt < primero or (dias and dt.weekday() not in dias):
                continue
            if dt.timestamp() > limite or quedan == 0:
                return
            if quedan is not None:
                quedan -= 1
            if dt.timestamp() >= desde:
                yield dt
        base += paso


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
