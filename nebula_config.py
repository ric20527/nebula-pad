"""Lo que se elige en la app: se guarda en ~/.config/nebula/panel.json y el panel lo aplica solo."""
import copy, json, os, re
from pathlib import Path

import nebula_idioma
from nebula_local import BOTONES, CIUDAD, LAT, LON, PAD

RUTA = Path(os.environ.get("NEBULA_CONFIG") or Path.home() / ".config/nebula/panel.json")
PAGINAS = ("computadora", "ias", "impresoras", "programas", "reloj", "musica", "botones", "pomodoro")
INDICADORES = ("cpu", "gpu", "ram", "vram", "cpu_t", "gpu_t", "gpu_w", "fan", "disco")
BLOQUES = ("red", "discos", "curvas", "programas", "calendario", "nada")
ACCIONES = ("micro", "salida", "bloquear", "suspender", "captura", "nomolestar", "tema_pc")
MAX_BOTONES = 12  # 2 hojas de 6

DEFECTO = dict(
    idioma=nebula_idioma.de_la_pc(), tema="plano", formato="plano", propio=dict(fondo="#072850", acento="#00befa"),
    paginas=list(PAGINAS), juego=True, rotacion=0,
    indicadores=["cpu", "gpu", "ram"], izquierda="red", derecha="discos",
    botones=[dict(tipo="app", acceso=a, nombre=n) for a, n in BOTONES] + [None] * max(0, MAX_BOTONES - len(BOTONES)),
    brillo=dict(dia=100, noche=50, madrugada=25, tocar=70, duerme=23, despierta=7),
    pomodoro=dict(trabajo=25, descanso=5, largo=15),
    avisos_escritorio=False, calendario="",
    pad=dict(ip=PAD, ciudad=CIUDAD, lat=float(LAT), lon=float(LON), mac=""))


def _color(v):
    try:
        return isinstance(v, str) and len(v) == 7 and v[0] == "#" and int(v[1:], 16) >= 0
    except ValueError:
        return False


def _entero(v, a, b):
    return isinstance(v, int) and not isinstance(v, bool) and a <= v <= b


def _numero(v, a, b):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and a <= float(v) <= b


def _mac(v):
    return isinstance(v, str) and (not v.strip() or bool(re.fullmatch(r"([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}", v.strip())))


def _boton(b):
    if not isinstance(b, dict):
        return None
    nombre = b.get("nombre")
    if not isinstance(nombre, str) or not nombre.strip():
        return None
    nombre = nombre.strip()[:40]
    tipo = b.get("tipo") or ("app" if b.get("acceso") else None)
    if tipo == "app":
        acc = b.get("acceso")
        if isinstance(acc, str) and acc.endswith(".desktop") and "/" not in acc:
            return dict(tipo="app", acceso=acc, nombre=nombre)
    elif tipo == "accion":
        act = b.get("accion")
        if act in ACCIONES:
            return dict(tipo="accion", accion=act, nombre=nombre)
    elif tipo == "comando":
        cmd = b.get("comando")
        if isinstance(cmd, str) and cmd.strip():
            return dict(tipo="comando", comando=cmd.strip()[:500], nombre=nombre)
    elif tipo == "webhook":
        url = b.get("url")
        if isinstance(url, str) and url.strip().startswith(("http://", "https://")):
            metodo = b.get("metodo") if b.get("metodo") in ("GET", "POST") else "POST"
            return dict(tipo="webhook", url=url.strip()[:500], metodo=metodo, nombre=nombre)
    return None


def revisar(c):
    """Configuración completa y válida: lo que venga mal queda como de fábrica."""
    from nebula_plano import FORMATOS, TEMAS
    r = copy.deepcopy(DEFECTO)
    if not isinstance(c, dict):
        return r
    if c.get("idioma") in nebula_idioma.IDIOMAS:
        r["idioma"] = c["idioma"]
    if c.get("tema") in TEMAS or c.get("tema") == "propio":
        r["tema"] = c["tema"]
    if c.get("formato") in FORMATOS:
        r["formato"] = c["formato"]
    for k in r["propio"]:
        if isinstance(c.get("propio"), dict) and _color(c["propio"].get(k)):
            r["propio"][k] = c["propio"][k]
    if isinstance(c.get("paginas"), list):
        p = list(dict.fromkeys(x for x in c["paginas"] if x in PAGINAS))
        r["paginas"] = p or r["paginas"]  # al menos una
    if isinstance(c.get("juego"), bool):
        r["juego"] = c["juego"]
    if _entero(c.get("rotacion"), 0, 600):
        r["rotacion"] = 0 if c["rotacion"] < 5 else c["rotacion"]
    i = c.get("indicadores")
    if isinstance(i, list) and len(i) == 3 and all(x in INDICADORES for x in i):
        r["indicadores"] = i
    for k in ("izquierda", "derecha"):
        if c.get(k) in BLOQUES:
            r[k] = c[k]
    if isinstance(c.get("botones"), list):
        r["botones"] = [_boton(b) for b in (c["botones"] + [None] * MAX_BOTONES)[:MAX_BOTONES]]
    b = c.get("brillo")
    if isinstance(b, dict):
        for k, tope in (("dia", 100), ("noche", 100), ("madrugada", 100), ("tocar", 100)):
            if _entero(b.get(k), 5, tope):  # nunca apagada del todo
                r["brillo"][k] = b[k]
        for k in ("duerme", "despierta"):
            if _entero(b.get(k), 0, 23):
                r["brillo"][k] = b[k]
    pomo = c.get("pomodoro")
    if isinstance(pomo, dict):
        for k in ("trabajo", "descanso", "largo"):
            if _entero(pomo.get(k), 1, 180):
                r["pomodoro"][k] = pomo[k]
    if isinstance(c.get("avisos_escritorio"), bool):
        r["avisos_escritorio"] = c["avisos_escritorio"]
    if isinstance(c.get("calendario"), str):
        r["calendario"] = c["calendario"].strip()[:300]
    pad = c.get("pad")
    if isinstance(pad, dict):
        if isinstance(pad.get("ip"), str) and pad["ip"].strip() and not any(ch.isspace() for ch in pad["ip"].strip()):
            r["pad"]["ip"] = pad["ip"].strip()[:64]
        if isinstance(pad.get("ciudad"), str) and pad["ciudad"].strip():
            r["pad"]["ciudad"] = pad["ciudad"].strip()[:60]
        if _numero(pad.get("lat"), -90, 90):
            r["pad"]["lat"] = round(float(pad["lat"]), 4)
        if _numero(pad.get("lon"), -180, 180):
            r["pad"]["lon"] = round(float(pad["lon"]), 4)
        if _mac(pad.get("mac")):
            r["pad"]["mac"] = pad["mac"].strip().replace("-", ":").upper()
    return r


def leer():
    try:
        return revisar(json.loads(RUTA.read_text()))
    except (OSError, ValueError):
        return copy.deepcopy(DEFECTO)


def guardar(c):
    c = revisar(c)
    RUTA.parent.mkdir(parents=True, exist_ok=True)
    nuevo = RUTA.with_suffix(".nuevo")
    nuevo.write_text(json.dumps(c, ensure_ascii=False, indent=1))
    nuevo.replace(RUTA)
    return c


CFG = copy.deepcopy(DEFECTO)  # la que se está usando


def usar(c):
    from nebula_plano import aplicar
    CFG.clear()
    CFG.update(c)
    nebula_idioma.usar(c["idioma"])
    aplicar(c["tema"], c["formato"], c["propio"])


class Vigia:
    """Avisa cuando la app guardó algo nuevo."""

    def __init__(self):
        self.marca = None

    def cambio(self):
        try:
            e = RUTA.stat()
            m = (e.st_mtime_ns, e.st_size, e.st_ino)
        except OSError:
            m = 0
        if m == self.marca:
            return False
        self.marca = m
        usar(leer())
        return True
