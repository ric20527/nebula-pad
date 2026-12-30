"""Clima actual de Open-Meteo (gratis, sin cuenta). Lo usan el Pad y la PC."""
import json, threading, time, urllib.request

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


def consultar():
    """(temperatura, código, es de día, mínima, máxima, % de lluvia)"""
    url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
           "&current=temperature_2m,weather_code,is_day"
           "&daily=temperature_2m_max,temperature_2m_min,precipitation_probability_max"
           "&timezone=auto&forecast_days=1" % (LAT, LON))
    with urllib.request.urlopen(url, timeout=15) as r:
        d = json.loads(r.read().decode())
    a, dia = d["current"], d["daily"]
    lluvia = dia["precipitation_probability_max"][0]
    return (round(a["temperature_2m"]), a["weather_code"], bool(a["is_day"]), round(dia["temperature_2m_min"][0]),
            round(dia["temperature_2m_max"][0]), None if lluvia is None else round(lluvia))


class Clima:
    """Consulta en segundo plano; actual() nunca espera a la red."""

    def __init__(self):
        self._dato = None  # (momento, clima)
        threading.Thread(target=self._bucle, daemon=True).start()

    def _bucle(self):
        while True:
            try:
                self._dato = (time.monotonic(), consultar())
                espera = CADA
            except Exception as e:  # sin red o respuesta rara: se reintenta
                print("clima:", e, flush=True)
                espera = REINTENTO if self._dato is None else 5 * REINTENTO
            time.sleep(espera)

    def actual(self):
        d = self._dato
        return d[1] if d and time.monotonic() - d[0] < VENCE else None
