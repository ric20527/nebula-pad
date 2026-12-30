"""Clima actual y pronóstico de Open-Meteo (gratis, sin cuenta). Lo usan el Pad y la PC."""
import json, threading, time, urllib.parse, urllib.request

from nebula_local import CIUDAD, LAT, LON

CADA, REINTENTO, VENCE = 15 * 60, 30, 2 * 3600  # segundos

# código WMO -> (texto, dibujo)
CODIGOS = {0: ("despejado", "sol"), 1: ("casi despejado", "sol"), 2: ("algo nublado", "parcial"),
           3: ("nublado", "nube"), 45: ("niebla", "niebla"), 48: ("niebla", "niebla"),
           51: ("llovizna", "lluvia"), 53: ("llovizna", "lluvia"), 55: ("llovizna", "lluvia"),
           56: ("llovizna helada", "lluvia"), 57: ("llovizna helada", "lluvia"),
           61: ("lluvia débil", "lluvia"), 63: ("lluvia", "lluvia"), 65: ("lluvia fuerte", "lluvia"),
           66: ("lluvia helada", "lluvia"), 67: ("lluvia helada", "lluvia"),
           71: ("nieve", "nieve"), 73: ("nieve", "nieve"), 75: ("nieve fuerte", "nieve"), 77: ("nieve", "nieve"),
           80: ("chaparrones", "lluvia"), 81: ("chaparrones", "lluvia"), 82: ("chaparrones fuertes", "lluvia"),
           85: ("nieve", "nieve"), 86: ("nieve", "nieve"),
           95: ("tormenta", "rayo"), 96: ("tormenta y granizo", "rayo"), 99: ("tormenta y granizo", "rayo")}


def _redondear(v):
    return None if v is None else round(v)


def consultar_todo(lat=LAT, lon=LON):
    """Devuelve (actual, dias, horas) con el clima actual, los próximos 3 días y las próximas 4 horas."""
    url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
           "&current=temperature_2m,weather_code,is_day"
           "&hourly=temperature_2m,weather_code,precipitation_probability,is_day"
           "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max"
           "&timezone=auto&forecast_days=4" % (lat, lon))
    with urllib.request.urlopen(url, timeout=15) as r:
        d = json.loads(r.read().decode())
    a, dia = d["current"], d["daily"]
    actual = (round(a["temperature_2m"]), a["weather_code"], bool(a["is_day"]),
              round(dia["temperature_2m_min"][0]), round(dia["temperature_2m_max"][0]),
              _redondear(dia["precipitation_probability_max"][0]))
    dias = []
    fechas = dia.get("time", [])
    for i in range(1, min(4, len(fechas))):
        dias.append((fechas[i], dia["weather_code"][i], round(dia["temperature_2m_min"][i]),
                     round(dia["temperature_2m_max"][i]), _redondear(dia["precipitation_probability_max"][i])))
    horas = []
    h = d.get("hourly") or {}
    ht = h.get("time") or []
    ahora_iso = str(a.get("time") or "")[:13]
    salto = 0
    for idx, t_iso in enumerate(ht):
        if t_iso[:13] > ahora_iso:
            if salto % 3 == 0:
                horas.append((t_iso[11:16], round(h["temperature_2m"][idx]), h["weather_code"][idx],
                              bool(h["is_day"][idx]), _redondear(h["precipitation_probability"][idx])))
                if len(horas) >= 4:
                    break
            salto += 1
    return actual, dias, horas


def consultar(lat=LAT, lon=LON):
    """(temperatura, código, es de día, mínima, máxima, % de lluvia)"""
    return consultar_todo(lat, lon)[0]


def buscar_ciudad(nombre):
    """Busca ciudades en Open-Meteo Geocoding (usado por la app)."""
    q = urllib.parse.urlencode({"name": nombre.strip(), "count": 6, "language": "es", "format": "json"})
    with urllib.request.urlopen("https://geocoding-api.open-meteo.com/v1/search?" + q, timeout=10) as r:
        d = json.loads(r.read().decode())
    res = []
    for x in d.get("results") or []:
        partes = [p for p in (x.get("name"), x.get("admin1"), x.get("country")) if p]
        res.append(dict(ciudad=x.get("name", ""), detalle=", ".join(partes),
                        lat=round(float(x["latitude"]), 4), lon=round(float(x["longitude"]), 4)))
    return res


class Clima:
    """Consulta en segundo plano; actual() nunca espera a la red."""

    def __init__(self, lat=LAT, lon=LON):
        self._lat, self._lon = float(lat), float(lon)
        self._dato = None  # (momento, (actual, dias, horas))
        self._evento = threading.Event()
        threading.Thread(target=self._bucle, daemon=True).start()

    def configurar(self, lat, lon):
        lat, lon = float(lat), float(lon)
        if abs(lat - self._lat) > 0.0005 or abs(lon - self._lon) > 0.0005:
            self._lat, self._lon = lat, lon
            self._dato = None
            self._evento.set()

    def _bucle(self):
        while True:
            self._evento.clear()
            lat, lon = self._lat, self._lon
            try:
                self._dato = (time.monotonic(), consultar_todo(lat, lon))
                espera = CADA
            except Exception as e:  # sin red o respuesta rara: se reintenta
                print("clima:", e, flush=True)
                espera = REINTENTO if self._dato is None else 5 * REINTENTO
            self._evento.wait(espera)

    def _vigente(self):
        d = self._dato
        return d[1] if d and time.monotonic() - d[0] < VENCE else None

    def actual(self):
        v = self._vigente()
        return v[0] if v else None

    def pronostico(self):
        """(dias, horas) o (None, None) si no hay datos vigentes."""
        v = self._vigente()
        return (v[1], v[2]) if v else (None, None)
