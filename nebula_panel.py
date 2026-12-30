#!/usr/bin/env python3
"""Panel de estadísticas de la PC en un Creality Nebula Pad (480x272).

  python3 nebula_panel.py                     muestra el panel (Ctrl+C para salir)
  python3 nebula_panel.py --host 192.168.x.x  si cambió la IP del Pad
  python3 nebula_panel.py --vista vista.png   solo guarda una imagen (--pagina 0 a 3)

  python3 nebula_panel.py --reloj             el Pad queda con un reloj propio al cerrar
                                              (dedo 3 s: vuelve Creality; si está instalado, reinicia)

Agregá --girar para dar vuelta la imagen 180°. Con --reloj también hay un botón
arriba a la derecha de la pantalla, y se conserva la última posición elegida.
Tocar la pantalla pasa a la página siguiente: Sistema, IAs, Procesos, Reloj.
"""
import argparse, glob, json, os, select, signal, struct, subprocess, sys, tempfile, threading, time, zlib
from collections import deque
from datetime import datetime
from pathlib import Path

import psutil
from PIL import Image

from nebula_botones import Botones, icono as icono_programa
from nebula_calendario import Calendario
from nebula_clima import CIUDAD, CODIGOS, Clima
from nebula_bambu import Impresoras
from nebula_config import CFG, PAGINAS as CLAVES, Vigia, leer as leer_config, usar as usar_config
from nebula_ias import Ias
from nebula_idioma import dia_corto, fecha_corta, fecha_larga, t
from nebula_juego import Juego
from nebula_local import PAD
from nebula_musica import Musica
from nebula_permisos import Permisos, dibujar_aviso
from nebula_plano import (C, PIE, Plano, alerta, ancho, calibrar_pad, entra, fondo_reloj, generar, icono, identidad, legible, letra,
                          letras_reloj, modelo, partir, recortar, titulo)
from nebula_pomodoro import Pomodoro
from nebula_sensores import SensoresGPU


def leer_num(ruta):
    try:
        return int(Path(ruta).read_text())
    except (OSError, ValueError):
        return None


def tasa(b):
    for unidad in ("B/s", "KB/s", "MB/s", "GB/s"):
        if b < 1000 or unidad == "GB/s":
            return f"{b:.0f} {unidad}" if b >= 100 or unidad == "B/s" else f"{b:.1f} {unidad}"
        b /= 1000


def interfaz_red():
    """Interfaz de la ruta por defecto: evita contar docker o tailscale."""
    try:
        for linea in Path("/proc/net/route").read_text().splitlines()[1:]:
            campos = linea.split()
            if campos[1] == "00000000":
                return campos[0]
    except OSError:
        pass
    return None


class Datos:
    def __init__(self):
        self.hist = {k: deque([0] * 60, maxlen=60) for k in ("cpu", "gpu", "baja", "sube")}
        self.red = None
        self.sensores = SensoresGPU()
        self.procs, self.procs_t = [], 0
        self.clima = Clima(CFG["pad"]["lat"], CFG["pad"]["lon"])
        self.ias = Ias()
        self.juego = Juego()
        self.musica = Musica()
        self.botones = Botones(self.musica)
        self.impresoras = Impresoras()
        self.pomodoro = Pomodoro(CFG["pomodoro"])
        self.calendario = Calendario(CFG["calendario"])
        self.reloj_vista = 1  # 1: 3 días (por defecto), 2: próximas horas, 0: regla 24h
        psutil.cpu_percent()
        self.procesos()

    def aplicar_config(self):
        self.clima.configurar(CFG["pad"]["lat"], CFG["pad"]["lon"])
        self.pomodoro.configurar(CFG["pomodoro"])
        self.calendario.configurar(CFG["calendario"])

    def procesos(self):
        """Programas agrupados por nombre: [(nombre, % de CPU total, bytes)]. Se mide cada 2 s."""
        if time.monotonic() - self.procs_t < 2:
            return self.procs
        suma = {}
        for p in psutil.process_iter(["name", "cpu_percent", "memory_info"]):
            i = p.info
            if not i["name"] or not i["memory_info"]:
                continue
            nombre = i["name"].split("/")[0]  # kworker/u48:6 -> kworker
            c, m = suma.get(nombre, (0, 0))
            # sin la parte compartida, que si no se contaría una vez por proceso
            propia = max(0, i["memory_info"].rss - i["memory_info"].shared)
            suma[nombre] = (c + (i["cpu_percent"] or 0) / psutil.cpu_count(), m + propia)
        self.procs = [(n, c, m) for n, (c, m) in suma.items()]
        self.procs_t = time.monotonic()
        return self.procs

    def _red(self):
        nombre, ahora = interfaz_red(), time.monotonic()
        c = psutil.net_io_counters(pernic=True).get(nombre)
        baja = sube = 0
        if c and self.red and self.red[0] == nombre:
            dt = max(ahora - self.red[1], 0.001)
            baja = max(0, c.bytes_recv - self.red[2]) / dt
            sube = max(0, c.bytes_sent - self.red[3]) / dt
        self.red = (nombre, ahora, c.bytes_recv, c.bytes_sent) if c else None
        return baja, sube

    def tomar(self):
        temps = psutil.sensors_temperatures()

        def temp(chip):
            return temps[chip][0].current if temps.get(chip) else None

        discos = []
        for p in psutil.disk_partitions():
            if p.mountpoint == "/" or p.mountpoint.startswith(("/run/media/", "/media/", "/mnt/")):
                try:
                    u = psutil.disk_usage(p.mountpoint)
                except OSError:
                    continue
                nombre = t("Sistema") if p.mountpoint == "/" else os.path.basename(p.mountpoint)
                discos.append((nombre, u.percent, u.free))
        baja, sube = self._red()
        g = self.sensores.leer(temps)
        d = dict(cpu=psutil.cpu_percent(), cpu_t=temp("k10temp") or temp("coretemp") or temp("zenpower"),
                 gpu=g["gpu"], gpu_t=g["gpu_t"], gpu_w=g["gpu_w"], gpu_w_cap=g["gpu_w_cap"],
                 fan_rpm=g["fan_rpm"], fan_pct=g["fan_pct"],
                 ram=psutil.virtual_memory(), baja=baja, sube=sube, discos=discos[:2],
                 vram=g["vram"], juego=self.juego.tomar())
        for k in self.hist:
            self.hist[k].append(d[k] or 0)
        return d


def indicador(que, d):
    """(nombre, valor de 0 a 100, dato chico, color, color del dato)"""
    def grados(g):
        return "" if g is None else f"{g:.0f} °C"

    gib = 1024 ** 3
    if que in ("cpu", "gpu"):
        g = d[que + "_t"]
        return que.upper(), d[que], grados(g), alerta(d[que], 80, 92), alerta(g, 75, 88, C.TEXTO)
    if que in ("cpu_t", "gpu_t"):
        return "Temp. " + que[:3].upper(), d[que], "°C", alerta(d[que], 75, 88), None
    if que == "gpu_w":
        w = d.get("gpu_w")
        if w is None:
            return t("Consumo"), None, "", None, None
        tope = d.get("gpu_w_cap") or 350.0
        pct = min(100.0, 100.0 * w / max(tope, 1.0))
        return t("Consumo"), pct, f"{w:.0f} W", alerta(pct, 85, 95), None
    if que == "fan":
        pct, rpm = d.get("fan_pct"), d.get("fan_rpm")
        if pct is None and rpm is None:
            return t("Ventil."), None, "", None, None
        dato = f"{rpm:.0f} RPM" if rpm is not None else f"{pct:.0f}%"
        return t("Ventil."), pct, dato, alerta(pct, 80, 95), None
    if que == "ram":
        return "RAM", d["ram"].percent, f"{(d['ram'].total - d['ram'].available) / gib:.1f} GB", alerta(d["ram"].percent, 80, 92), None
    if que == "vram":
        if len(d["vram"]) != 2 or None in d["vram"] or not d["vram"][1]:
            return "VRAM", None, "", None, None
        usada, total = d["vram"]
        return "VRAM", 100 * usada / total, f"{usada / gib:.1f} GB", alerta(100 * usada / total, 85, 95), None
    if not d["discos"]:
        return t("Disco"), None, "", None, None
    _, pct, libre = d["discos"][0]
    return t("Disco"), pct, f"{libre / 1e9:.0f} GB", alerta(pct, 80, 92), None


def bloque(p, x, que, d, datos):
    """Media franja de abajo de la página de la computadora: de x a x + 217."""
    hist, f = datos.hist, letra(14)
    if que == "red":
        p.texto(x, 170, t("Red"), titulo(16))
        baja, sube = t("baja {}").format(tasa(d["baja"])), t("sube {}").format(tasa(d["sube"]))
        f = min(entra(baja, 14, 88, letra), entra(sube, 14, 88, letra), key=lambda q: q.size)
        p.texto(x + 217, 170, sube, f, C.SEGUNDO, "rs")
        p.texto(x + 123, 170, baja, f, C.ACENTO, "rs")
        tope = max(max(hist["baja"]), max(hist["sube"]), 100_000)
        p.curva(x, 180, 217, 50, hist["baja"], tope, C.ACENTO)
        p.curva(x, 180, 217, 50, hist["sube"], tope, C.SEGUNDO, 1.2)
    elif que == "curvas":
        p.texto(x, 170, t("Uso"), titulo(16))
        p.texto(x + 150, 170, f"CPU {d['cpu']:.0f}%", f, C.ACENTO, "rs")
        p.texto(x + 217, 170, "GPU --" if d["gpu"] is None else f"GPU {d['gpu']:.0f}%", f, C.SEGUNDO, "rs")
        p.curva(x, 180, 217, 50, hist["cpu"], 100, C.ACENTO)
        p.curva(x, 180, 217, 50, hist["gpu"], 100, C.SEGUNDO, 1.2)
    elif que == "discos":
        for i, (nombre, pct, libre) in enumerate(d["discos"]):
            y = 170 + i * 36
            p.texto(x, y, recortar(nombre.capitalize(), titulo(16), 110), titulo(16))
            p.texto(x + 217, y, t("{} GB libres").format(f"{libre / 1e9:.0f}"), f, C.LINEA, "rs")
            p.barra(x, y + 7, 217, 10, pct, alerta(pct, 80, 92))
    elif que == "programas":
        for i, (nombre, pct, _) in enumerate(sorted(datos.procesos(), key=lambda q: -q[1])[:2]):
            y = 170 + i * 36
            p.texto(x, y, recortar(nombre, titulo(16), 145), titulo(16))
            p.texto(x + 217, y, f"{pct:.1f}%", f, C.LINEA, "rs")
            p.barra(x, y + 7, 217, 10, pct)
    elif que == "calendario":
        p.texto(x, 170, t("Próximos eventos"), titulo(15))
        evs = datos.calendario.proximos(2) if hasattr(datos, "calendario") else []
        if not evs:
            p.texto(x, 200, t("Sin eventos"), f, C.LINEA)
        for i, ev in enumerate(evs):
            y = 196 + i * 24
            h = datetime.fromtimestamp(ev["inicio"])
            cuando = dia_corto(h.weekday()) + " " + h.strftime("%H:%M") if h.date() != datetime.now().date() else h.strftime("%H:%M")
            p.texto(x, y, cuando, letra(13, 600), C.ACENTO)
            p.texto(x + 56, y, recortar(legible(ev["titulo"]), letra(14), 160), letra(14), C.TEXTO)


def pagina_sistema(p, d, datos):
    abajo = (5, 152, 240, PIE), (240, 152, 475, PIE)
    if p.f in ("laboratorio", "bloques"):  # los indicadores traen su propio fondo
        p.zonas(*abajo, tonos=(None, 3))
    else:
        p.zonas((5, 5, 475, 152), *abajo)
    for cx, que in zip((86, 232, 378), CFG["indicadores"]):
        nombre, pct, dato, color, color_dato = indicador(que, d)
        p.dial(cx, 82, nombre, pct, dato, color, color_dato)
    bloque(p, 14, CFG["izquierda"], d, datos)
    bloque(p, 250, CFG["derecha"], d, datos)


def pagina_procesos(p, d, datos):
    procs = datos.procesos()
    p.zonas((5, 5, 240, PIE), (240, 5, 475, PIE))
    for x, nombre, col in ((14, "Procesador", 1), (250, "Memoria", 2)):
        p.texto(x, 27, t(nombre), titulo(17))
        for i, q in enumerate(sorted(procs, key=lambda q: -q[col])[:5]):
            y = 55 + i * 38
            if col == 1:
                valor, pct = f"{q[1]:.1f}%", q[1]
            else:
                valor, pct = f"{q[2] / 1024 ** 3:.1f} GB" if q[2] > 1e9 else f"{q[2] / 1024 ** 2:.0f} MB", 100 * q[2] / d["ram"].total
            p.texto(x, y, recortar(q[0], letra(15), 150), letra(15), C.LINEA)
            p.texto(x + 217, y, valor, titulo(16), C.TEXTO, "rs")
            p.barra(x, y + 7, 217, 8, pct)


def _dia_semana_iso(fecha_iso):
    try:
        return datetime.strptime(fecha_iso, "%Y-%m-%d").weekday()
    except ValueError:
        return 0


def pagina_reloj(p, d, datos):
    n = datetime.now()
    vista = getattr(datos, "reloj_vista", 0)
    dias, horas = datos.clima.pronostico() if hasattr(datos.clima, "pronostico") else (None, None)
    if vista == 1 and not dias:
        vista = 0
    if vista == 2 and not horas:
        vista = 0
    if vista == 0:
        fondo_reloj(p)
        x = 18 + 444 * (n.hour * 60 + n.minute) / 1440
        p.linea((18, 189, x, 189), C.ACENTO, 3)
        p.poligono((x - 6, 180, x + 6, 180, x, 195), C.TEXTO)
    else:
        p.zonas((5, 5, 286, 170), (286, 5, 475, 170), (5, 170, 475, PIE), tonos=(0, None, 3))
        if vista == 1:
            for i, (fecha_iso, codigo, mini, maxi, lluvia) in enumerate(dias[:3]):
                x0 = 14 + i * 154
                nom = dia_corto(_dia_semana_iso(fecha_iso)).capitalize()
                _, tipo = CODIGOS.get(codigo, ("sin datos", "nube"))
                ic = icono(tipo, True).resize((30 * 4, 28 * 4), Image.LANCZOS)
                p.pegar(ic, x0, 188)
                p.texto(x0 + 36, 200, nom, titulo(16), C.ACENTO)
                p.texto(x0 + 36, 220, f"{mini}° / {maxi}°", letra(14), C.TEXTO)
                if lluvia is not None:
                    p.texto(x0 + 112, 220, f"{lluvia}%", letra(13), C.LINEA)
        else:
            for i, (hh, temp_h, codigo, dia_h, lluvia) in enumerate(horas[:4]):
                x0 = 14 + i * 116
                _, tipo = CODIGOS.get(codigo, ("sin datos", "nube"))
                ic = icono(tipo, dia_h).resize((26 * 4, 24 * 4), Image.LANCZOS)
                p.pegar(ic, x0, 190)
                p.texto(x0 + 31, 200, hh, letra(14, 600), C.ACENTO)
                p.texto(x0 + 31, 219, f"{temp_h}°" + (f" · {lluvia}%" if lluvia is not None else ""), letra(14), C.TEXTO)
    l = letras_reloj()
    p.texto(146, 112, n.strftime("%H:%M"), l["hora"], C.TEXTO, "ms")
    p.texto(146, 150, fecha_larga(n.weekday(), n.day, n.month), l["fecha"], C.ACENTO, "ms")
    clima = datos.clima.actual()
    ciudad = CFG.get("pad", {}).get("ciudad") or CIUDAD
    p.texto(300, 28, recortar(ciudad, titulo(16), 130), titulo(16))
    if clima:
        temp, codigo, dia, mini, maxi, lluvia = clima
        texto, tipo = CODIGOS.get(codigo, ("sin datos", "nube"))
        p.pegar(icono(tipo, dia), 298, 42)
        p.texto(372, 87, f"{temp}°", l["temp"])
        p.texto(300, 122, recortar(t(texto).capitalize(), titulo(16), 168), titulo(16))
        p.texto(300, 141, t("mín {}°   máx {}°").format(mini, maxi), letra(14), C.LINEA)
        if lluvia is not None:
            p.texto(300, 159, t("lluvia {}%").format(lluvia), letra(14), C.LINEA)
    else:
        p.texto(300, 80, t("sin datos del clima"), letra(14), C.LINEA)
    ev = datos.calendario.proximo() if hasattr(datos, "calendario") else None
    if ev and ev["inicio"] - time.time() < 24 * 3600:
        h = datetime.fromtimestamp(ev["inicio"])
        et = t("ahora: {}").format(legible(ev["titulo"])) if ev["inicio"] <= time.time() else t("próx. {}").format(f"{h.strftime('%H:%M')} {legible(ev['titulo'])}")
        return [(115, f"CPU {d['cpu']:.0f}%  RAM {d['ram'].percent:.0f}%", letra(13), C.TEXTO),
                (245, et, letra(14, 600), C.ACENTO)]
    seg = int(time.time() - psutil.boot_time())
    dias_u, h, m = seg // 86400, seg // 3600 % 24, seg // 60 % 60
    activa = f"{dias_u} d {h} h" if dias_u else f"{h} h {m} min"
    cpu = f"CPU {d['cpu']:.0f}%" + (f"  {d['cpu_t']:.0f} °C" if d["cpu_t"] is not None else "")
    return [(115, cpu, letra(14), C.TEXTO), (90, f"RAM {d['ram'].percent:.0f}%", letra(14), C.TEXTO),
            (155, t("encendida {}").format(activa), letra(14), C.TEXTO)]


def tocar_reloj(datos, pagina, x, y):
    """Tocar el clima o la franja inferior alterna pronóstico 3 días -> próximas horas -> regla 24h."""
    if PAGINAS[pagina][1] is not pagina_reloj:
        return False
    if (x >= 286 and 52 <= y < 170) or (170 <= y < PIE):
        dias, horas = datos.clima.pronostico() if hasattr(datos.clima, "pronostico") else (None, None)
        if dias or horas:
            datos.reloj_vista = (getattr(datos, "reloj_vista", 1) + 1) % 3
            if datos.reloj_vista == 1 and not dias:
                datos.reloj_vista = 2 if horas else 0
            elif datos.reloj_vista == 2 and not horas:
                datos.reloj_vista = 0
            return True
    return False


def corto(n):
    for tope, letra in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if n >= tope:
            return f"{n / tope:.1f} {letra}".replace(".0 ", " ")
    return f"{n:.0f}"


def lapso(seg):
    m = max(0, int(seg // 60))
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min" if m < 1440 else f"{m // 1440} d {m % 1440 // 60} h"


def hace(m):
    return t("sin actividad") if not m else t("recién") if time.time() - m < 60 else t("hace {}").format(lapso(time.time() - m))


def pagina_ias(p, d, datos):
    ias, ahora = datos.ias.datos, time.time()
    p.zonas((5, 5, 240, 121), (240, 5, 475, 121), (5, 121, 240, PIE), (240, 121, 475, PIE))
    chica, media = letra(13), letra(14)

    def caja(x, y, nombre, estado, activo):
        fin = 429 if (x, y) == (240, 5) else x + 226  # deja libre el botón de girar
        p.texto(x + 10, y + 21, nombre, titulo(17))
        p.texto(fin, y + 21, estado, media, C.ACENTO if activo else C.LINEA, "rs")
        if activo:
            p.circulo(fin - ancho(estado, media) - 9, y + 16, 3, C.ACENTO, None)

    def sesiones(n):
        return t("en pausa") if not n else t("trabajando") if n == 1 else t("{} trabajando").format(n)

    def periodo(pct, vence):
        """(porcentaje, cuándo renueva); en cero si el período ya terminó."""
        if vence is not None and vence <= ahora:
            return 0, t("renovado")
        return pct, "" if vence is None else t("renueva en {}").format(lapso(vence - ahora))

    def filas(x, y, limites):
        for i, (nombre, pct, vence) in enumerate(limites[:2]):
            pct, cuando = periodo(pct, vence)
            b = y + 42 + i * 32
            p.texto(x + 10, b, t(nombre).rstrip("."), titulo(15))
            p.barra(x + 46, b - 10, 134, 9, pct, alerta(pct, 80, 95))
            p.texto(x + 226, b, f"{pct:.0f}%", titulo(17), C.TEXTO, "rs")
            p.texto(x + 46, b + 13, cuando, chica, C.LINEA)

    c, q = ias.get("claude"), ias.get("cuota_claude") or {}
    caja(5, 5, "Claude", sesiones(c["activas"]) if c else t("leyendo"), bool(c and c["activas"]))
    if c and q.get("limites"):
        filas(5, 5, q["limites"])
        pie = t(q["motivo"]) if q["motivo"] else t("{} escritos hoy, dato {}").format(corto(c["salida"]), hace(q["medido"]))
        p.texto(15, 113, recortar(pie, chica, 216), chica, C.LINEA)
    elif c:
        p.texto(15, 66, corto(c["salida"]), titulo(34))
        p.texto(23 + ancho(corto(c["salida"]), titulo(34)), 66, t("escritos hoy"), media, C.LINEA)
        p.texto(15, 88, t("{} leídos").format(corto(c["entrada"])), media, C.LINEA)
        p.texto(15, 108, recortar(t(q["motivo"]) if q.get("motivo") else hace(c["ultima"]), media, 216), media, C.LINEA)

    c = ias.get("codex")
    caja(240, 5, "Codex", sesiones(c["activas"]) if c else t("leyendo"), bool(c and c["activas"]))
    if c:
        filas(240, 5, c["limites"])
        p.texto(250, 113, t("dato {}").format(hace(c["medido"])) if c["limites"] else t("sin datos de uso"), chica, C.LINEA)

    c, q = ias.get("antigravity"), ias.get("cuota_antigravity") or {}
    caja(5, 121, "Antigravity", t("abierta" if c["abierta"] else "cerrada") if c else t("leyendo"), bool(c and c["abierta"]))
    if q.get("limites"):
        color = C.LINEA if ahora - q["medido"] > 300 else C.TEXTO  # apagado si el dato es viejo
        for i, (grupo, plazos) in enumerate(q["limites"][:2]):
            b = 164 + i * 36
            p.texto(15, b, recortar(grupo, titulo(15), 50), titulo(15), color)
            for x, plazo, nombre in ((68, "5 h", "5 h"), (153, "Sem.", t("Sem"))):
                if plazo not in plazos:  # pausado mientras rige el otro límite
                    p.caja(x, b - 10, x + 78, b - 2)
                    p.texto(x, b + 13, f"{nombre} --", chica, C.LINEA)
                    continue
                pct, cuando = periodo(*plazos[plazo])
                p.barra(x, b - 10, 78, 8, pct, alerta(pct, 80, 95))
                p.texto(x, b + 13, f"{nombre} {pct:.0f}%", letra(13, 700), color)
                falta = cuando.replace(t("renueva en {}").format(""), "").replace(" min", " m")
                libre = 78 - ancho(f"{nombre} {pct:.0f}% ", letra(13, 700))
                if ancho(falta, letra(12)) <= libre:
                    p.texto(x + 78, b + 13, falta, letra(12), C.LINEA, "rs")
                elif " " in falta:  # "3 d 11 h" -> "3 d"
                    p.texto(x + 78, b + 13, " ".join(falta.split()[:2]), letra(12), C.LINEA, "rs")
        p.texto(15, 231, t("dato {}").format(hace(q["medido"])), chica, C.LINEA)
    elif c:
        p.texto(15, 170, t("Última actividad"), media, C.LINEA)
        p.texto(15, 194, hace(c["ultima"]).capitalize(), titulo(21))

    c = ias.get("qwen")
    caja(240, 121, "Local", t(c["estado"]) if c else t("leyendo"), bool(c and c.get("modelo")))
    if c and c.get("modelo"):
        p.texto(250, 162, recortar(c["modelo"], media, 216), media, C.LINEA)
        v = f"{c['velocidad']:.0f}" if c["velocidad"] else "--"
        p.texto(250, 201, v, titulo(36))
        p.texto(258 + ancho(v, titulo(36)), 201, "tokens/s", media, C.LINEA)
        p.texto(250, 226, t("{} escritos desde que cargó").format(corto(c["total"])), chica, C.LINEA)
    elif c:
        p.texto(250, 170, "Radiance (Qwen)", media, C.LINEA)


def pieza(p, im, x, y, w, h):
    """Dibuja la pieza centrada en ese recuadro; se prepara una sola vez."""
    if (id(im), w, C.version) not in _piezas:
        if len(_piezas) > 8:
            _piezas.clear()
        _piezas[id(im), w, C.version] = (im, modelo(im, w, h))
    m = _piezas[id(im), w, C.version][1]
    if m:
        p.pegar(m, x + (w - m.width / 4) / 2, y + (h - m.height / 4) / 2)


_piezas = {}


def sin_pieza(p, cx, cy, r):
    """Cubo a línea de eje: todavía no hay pieza."""
    a, b = r * .87, r * .5
    for q in ((0, -r, a, -b, a, b, 0, r, -a, b, -a, -b, 0, -r), (-a, -b, 0, 0, a, -b), (0, 0, 0, r)):
        p.linea([v + (cx if i % 2 == 0 else cy) for i, v in enumerate(q)], C.EJE, .9)


def cuando_termina(v):
    h = time.localtime(v["termina"])
    dia = "" if h.tm_yday == time.localtime().tm_yday else dia_corto(h.tm_wday) + " "
    return f"{dia}{h.tm_hour:02d}:{h.tm_min:02d}"


def color_estado(v):
    if not v["conectada"] or v["estado"] in ("cancelada", "detenida"):
        return C.LINEA
    return {"PAUSE": C.AMBAR, "FAILED": C.ROJO, "FINISH": C.TEXTO}.get(v["codigo"], C.ACENTO if v["activa"] else C.LINEA)


def _pegar_camara(p, im, x0, y0, x1, y1):
    """Encaja el fotograma de la cámara en el recuadro manteniendo relación de aspecto."""
    w, h = int((x1 - x0) * 4), int((y1 - y0) * 4)
    q = min(w / im.width, h / im.height)
    nw, nh = max(1, round(im.width * q)), max(1, round(im.height * q))
    esc = im.resize((nw, nh), Image.BILINEAR)
    px, py = round(x0 * 4) + (w - nw) // 2, round(y0 * 4) + (h - nh) // 2
    p.im.paste(esc, (px, py))
    p.opacos.append((x0, y0, x1, y1))


def pagina_impresoras(p, d, datos):
    """Las dos impresoras con lo que imprimen; al tocar una, abre cámara en vivo, luz y pausa."""
    imp = datos.impresoras
    if imp.elegida is not None and imp.elegida < len(imp.lista):
        p.zonas((5, 5, 384, PIE), (384, 5, 475, PIE))
        q = imp.lista[imp.elegida]
        v = q.ver()
        vista = getattr(imp, "vista", "camara")
        if vista == "camara" and hasattr(q, "camara"):
            foto, est_cam = q.camara.ver()
            if foto:
                _pegar_camara(p, foto, 10, 10, 378, 222)
                p.caja(10, 10, 378, 222, None)
            else:
                if q.imagen:
                    pieza(p, q.imagen, 44, 16, 300, 184)
                else:
                    sin_pieza(p, 194, 104, 54)
                p.texto(194, 212, t(est_cam or "Conectando cámara…"), letra(14), C.ACENTO, "ms")
        else:
            if hasattr(q, "camara"):
                q.camara.cerrar()
            if q.imagen:
                pieza(p, q.imagen, 44, 16, 300, 192)
            else:
                sin_pieza(p, 194, 104, 54)
        if v["activa"] or v["codigo"] == "FINISH":
            p.linea((12, 229, 376, 229), C.EJE, .8)
            if v["pct"]:
                p.cota(12, 229, 12 + 3.64 * v["pct"], 229, color_estado(v), 1.6)
        # Columna derecha de controles (debajo del botón de girar en y=52)
        luz_on = bool(v.get("luz"))
        p.boton(390, 52, 469, 93, C.AMBAR if luz_on else C.LINEA, C.AMBAR if luz_on else None, 1.4)
        c_luz = C.BASE if luz_on else C.TEXTO
        p.circulo(409, 71, 6, None, c_luz, 1.8)
        p.linea((406, 79, 412, 79), c_luz, 2.0)
        p.texto(442, 73, t("Luz"), titulo(15), c_luz, "mm")

        p.boton(390, 99, 469, 139, C.ACENTO, None, 1.2)
        p.texto(429, 120, t("Pieza") if vista == "camara" else t("Cámara"), titulo(15), C.ACENTO, "mm")

        puede_pausar = v["conectada"] and v["codigo"] in ("RUNNING", "PAUSE")
        confirmando = puede_pausar and time.monotonic() < getattr(imp, "confirmar_pausa", 0.0)
        b_col = C.ROJO if confirmando else (C.LINEA if puede_pausar else C.EJE)
        p.boton(390, 145, 469, 187, b_col, C.ROJO if confirmando else None, 1.4 if confirmando else 1.1)
        etq_p = t("¿Confirmar?") if confirmando else (t("Seguir") if v["codigo"] == "PAUSE" else t("Pausar"))
        p.texto(429, 167, etq_p, entra(etq_p, 15, 74), C.BASE if confirmando else (C.TEXTO if puede_pausar else C.EJE), "mm")

        p.boton(390, 193, 469, 232, C.LINEA, None, 1.1)
        p.texto(429, 213, t("Volver"), titulo(15), C.TEXTO, "mm")

        texto = t("{}%, faltan {}").format(v["pct"], lapso(v["falta"])) if v["codigo"] == "RUNNING" and v["conectada"] else t(v["estado"]).capitalize()
        return [(85, v["nombre"], titulo(16), C.TEXTO), (205, v["archivo"] if v["codigo"] not in (None, "IDLE") else t("Sin impresión"), letra(14), C.LINEA),
                (180, texto, titulo(15), color_estado(v))]
    p.zonas((5, 5, 475, 121), (5, 121, 475, PIE))
    if not imp.lista:
        p.texto(240, 70, t("Falta conectar las impresoras"), titulo(20), C.TEXTO, "ms")
        p.texto(240, 160, t("En la PC: python3 nebula_impresoras.py"), letra(15), C.LINEA, "ms")
    for i, q in enumerate(imp.lista):
        y, v = 5 + i * 116, q.ver()
        color = color_estado(v)
        quieta = not v["conectada"] or not v["activa"] and v["codigo"] not in ("FINISH", "FAILED")
        if q.imagen and v["codigo"] != "IDLE":
            pieza(p, q.imagen, 16, y + 10, 104, 96)
        else:
            sin_pieza(p, 68, y + 58, 34)
        p.texto(152, y + 25, v["nombre"], titulo(22))
        if quieta:
            p.texto(152, y + 52, t(v["estado"]).capitalize(), titulo(17), color)
            if v["conectada"]:
                p.texto(152, y + 98, t("boquilla {}°   cama {}°").format(v["boquilla"], v["cama"]), letra(14), C.LINEA)
            continue
        if v["capas"]:  # altura impresa
            p.linea((135, y + 12, 135, y + 104), C.EJE, .8)
            if v["capa"]:
                p.cota(135, y + 104, 135, y + 104 - 92 * min(1, v["capa"] / v["capas"]), color, 1.4)
        p.texto(152, y + 43, recortar(v["archivo"], letra(14), 190), letra(14), C.LINEA)
        p.texto(424 if i == 0 else 465, y + 36, f"{v['pct']}%", titulo(32), C.TEXTO, "rs")
        p.barra(152, y + 50, 313, 11, v["pct"], color)
        izq = t(v["estado"]) if v["activa"] and v["estado"] != "imprimiendo" else t("capa {} de {}").format(v["capa"], v["capas"]) if v["capas"] else ""
        if v["activa"]:
            izq = izq.capitalize()
        chica = letra(14, 600 if color == C.AMBAR else 500)
        x = 152 + 3.13 * v["pct"]
        if v["activa"] and v["falta"] > 0:
            if x < 440:
                p.cota(x, y + 70, 465, y + 70)
            fin = t("faltan {}").format(lapso(v["falta"]))
            largo = fin if v["codigo"] == "PAUSE" else t("{}, termina {}").format(fin, cuando_termina(v))
            if ancho(largo, letra(15, 600)) + ancho(izq, chica) + 16 <= 313:
                fin = largo
            p.texto(465, y + 88, fin, letra(15, 600), C.TEXTO, "rs")
        elif not v["activa"]:
            p.texto(465, y + 88, t(v["estado"]).capitalize(), titulo(18), color, "rs")
        p.texto(152, y + 88, izq, chica, color if izq.lower() == t(v["estado"]).lower() else C.LINEA)
        p.texto(152, y + 106, t("boquilla {}°   cama {}°").format(v["boquilla"], v["cama"]), letra(13), C.LINEA)


def pagina_juego(p, d, datos):
    """Aparece sola mientras hay un juego abierto."""
    j = d["juego"]
    if not j:
        p.zonas((5, 5, 475, PIE))
        p.texto(240, 125, t("No hay ningún juego abierto"), titulo(20), C.TEXTO, "ms")
        return
    p.zonas((5, 5, 196, 150), (196, 5, 475, 150), (5, 150, 475, PIE))
    n = "--" if j["fps"] is None else f"{j['fps']:.0f}"
    p.texto(100, 92, n, entra(n, 92, 178), C.TEXTO, "ms")
    p.texto(100, 116, "FPS" if j["fps"] is not None else t("en pausa o cargando"), titulo(17), C.ACENTO, "ms")
    p.texto(100, 139, t("1% más lento {}").format(f"{j['bajo']:.0f}"), letra(14), C.LINEA, "ms")
    # FPS del último minuto, con la escala a la derecha
    tope = max(60, *j["hist"]) * 1.1
    paso = next(q for q in (30, 60, 120, 240, 480, 960, 10 ** 6) if tope / q <= 3.2)
    for v in range(paso, int(tope) + 1, paso):
        y = 158 + 72 * (1 - v / tope)
        p.linea((14, y, 438, y), C.EJE, .7)
        p.texto(467, y, str(v), letra(13), C.LINEA, "rm")
    p.linea((14, 230, 438, 230), C.EJE, .7)
    p.curva(14, 158, 424, 72, j["hist"], tope, C.ACENTO)

    gib = 1024 ** 3
    usada, total = d["vram"] if len(d["vram"]) == 2 else (None, None)
    ram = d["ram"].total - d["ram"].available
    filas = (("GPU", d["gpu"], "  ".join(q for q in (f"{j['gpu_w']:.0f} W" if j["gpu_w"] else "",
                                              f"{j['gpu_mhz'] / 1000:.1f} GHz" if j["gpu_mhz"] else "") if q), d["gpu_t"]),
             ("CPU", d["cpu"], f"{j['cpu_mhz'] / 1000:.1f} GHz" if j["cpu_mhz"] else "", d["cpu_t"]),
             ("VRAM", 100 * usada / total if usada is not None and total else None, t("{} de {} GB").format(f"{usada / gib:.1f}", f"{total / gib:.0f}") if usada is not None and total else "", None),
             ("RAM", d["ram"].percent, t("{} de {} GB").format(f"{ram / gib:.1f}", f"{d['ram'].total / gib:.0f}"), None))
    for i, (nombre, pct, dato, grados) in enumerate(filas):
        y = 27 + i * 34
        fin = 429 if i == 0 else 467  # deja libre el botón de girar
        p.texto(206, y, nombre, titulo(16))
        p.texto(296, y, "--" if pct is None else f"{pct:.0f}%", titulo(17), C.TEXTO, "rs")
        if grados is not None:
            p.texto(fin, y, f"{grados:.0f} °C", letra(14, 600), alerta(grados, 75, 88, C.TEXTO), "rs")
            fin -= 48
        while ancho(dato, letra(14)) > fin - 304:  # si no entra todo, lo primero
            dato = dato.rpartition("  ")[0]
        p.texto(fin, y, dato, letra(14), C.LINEA, "rs")
        # la GPU al máximo es lo normal jugando; en memoria sí conviene avisar
        p.barra(206, y + 6, 261, 9, pct or 0, alerta(pct, 85, 95) if i > 1 else C.ACENTO)
    return [(87, datetime.now().strftime("%H:%M"), titulo(20), C.TEXTO), (230, j["nombre"], titulo(16), C.TEXTO),
            (0, t("jugando {}").format(lapso(time.time() - j["desde"])), letra(14), C.LINEA)]


# botones de la página de música: (acción, x0, x1)
BOTONES = (("ant", 14, 82), ("pausa", 88, 166), ("sig", 172, 240), ("mudo", 254, 312), ("menos", 318, 368), ("mas", 416, 466))
BOTON_Y = (160, 230)
# franja superior rápida en música: reproductor, salida de audio y micrófono
MUSICA_EXTRA = (("reproductor", 138, 274), ("salida", 280, 392), ("micro", 398, 466))
MUSICA_EXTRA_Y = (99, 128)


def minutos(s):
    s = int(s)
    return f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _icono_micro(p, cx, cy, mudo, color, escala=1.0):
    s = escala
    p.caja(cx - 4 * s, cy - 11 * s, cx + 4 * s, cy + 1 * s, color, None)
    p.arco(cx, cy - 1 * s, 8 * s, 0, 180, color, 1.8 * s)
    p.linea((cx, cy + 7 * s, cx, cy + 12 * s), color, 1.8 * s)
    p.linea((cx - 5 * s, cy + 12 * s, cx + 5 * s, cy + 12 * s), color, 1.8 * s)
    if mudo:
        p.linea((cx - 10 * s, cy - 10 * s, cx + 10 * s, cy + 10 * s), color, 2.2 * s)


def pagina_musica(p, d, datos):
    m = datos.musica.ver()
    hay = bool(m["programa"])
    p.zonas((5, 5, 475, PIE))
    p.caja(14, 14, 124, 124)
    if m["tapa"]:
        p.im.paste(m["tapa"], (56, 56))
        p.caja(14, 14, 124, 124, None)
    else:  # un disco en líneas
        for r in (46, 38, 30, 15):
            p.circulo(69, 69, r, None, C.EJE if r != 46 else C.LINEA)
        p.circulo(69, 69, 4, None)
    y = 32
    if hay:
        nombre = legible(m["titulo"]) or t("Sin título")
        lineas = partir(nombre, titulo(20), 288)
        if len(lineas) > 2:
            lineas = [lineas[0], recortar(" ".join(lineas[1:]), titulo(20), 288)]
        for renglon in lineas:
            p.texto(138, y, renglon, titulo(20))
            y += 23
        if legible(m["artista"]):
            p.texto(138, min(y, 88), recortar(legible(m["artista"]), letra(15), 326), letra(15), C.LINEA)
    else:
        p.texto(138, y, t("No hay nada sonando"), titulo(21))
        p.texto(138, y + 24, t("Poné música o un video en la PC"), letra(15), C.LINEA)

    # Franja rápida: selector de reproductor, salida de audio y mute de micrófono
    ey0, ey1 = MUSICA_EXTRA_Y
    ecy = (ey0 + ey1) / 2
    if hay:
        multi = m.get("reproductores", 0) > 1
        etq = recortar(legible(m["programa"]), letra(13), 104 if multi else 128)
        if multi:
            p.boton(138, ey0, 274, ey1, C.ACENTO if m["suena"] else C.LINEA, None, 1.0)
            p.texto(146, ecy + 1, f"{etq} ({m['reproductores']})", letra(13, 600), C.ACENTO if m["suena"] else C.TEXTO, "lm")
        else:
            p.texto(138, ecy + 1, ("{}" if m["suena"] else t("{}, en pausa")).format(etq), letra(13), C.ACENTO if m["suena"] else C.LINEA, "lm")
    if m.get("salida"):
        activo_s = m.get("salidas", 0) > 1
        p.boton(280, ey0, 392, ey1, C.LINEA if activo_s else C.EJE, None, 1.0)
        p.texto(336, ecy + 1, recortar(m["salida"], letra(13), 102), letra(13, 600 if activo_s else 500), C.TEXTO if activo_s else C.LINEA, "mm")
    mic_mudo = m.get("mic_mudo")
    if mic_mudo is not None:
        p.boton(398, ey0, 466, ey1, C.ROJO if mic_mudo else C.LINEA, C.ROJO if mic_mudo else None, 1.2)
        c_mic = C.BASE if mic_mudo else C.TEXTO
        _icono_micro(p, 415, ecy, mic_mudo, c_mic, 0.72)
        p.texto(445, ecy + 1, t("mudo") if mic_mudo else "mic", letra(12, 600), c_mic, "mm")

    if m["largo"] and m["pos"] is not None:
        p.texto(14, 147, minutos(m["pos"]), entra(minutos(m["pos"]), 14, 46, letra))
        p.texto(466, 147, minutos(m["largo"]), entra(minutos(m["largo"]), 14, 46, letra), C.LINEA, "rs")
        p.barra(66, 137, 348, 9, 100 * m["pos"] / m["largo"])
    else:
        p.linea((14, 142, 466, 142), C.EJE)

    a, b = BOTON_Y
    cy = (a + b) / 2
    for que, x0, x1 in BOTONES:
        activo = m["volumen"] is not None if que in ("mudo", "mas", "menos") else m[que]
        color = C.TEXTO if activo else C.EJE
        lleno = que == "mudo" and m["mudo"]
        p.boton(x0, a, x1, b, C.LINEA if activo else C.EJE, C.AMBAR if lleno else None)
        if lleno:
            color = C.BASE
        cx = (x0 + x1) / 2
        if que == "pausa" and m["suena"]:
            for x in (cx - 10, cx + 4):
                p.caja(x, cy - 14, x + 6, cy + 14, color, None)
        elif que == "pausa":
            p.poligono((cx - 10, cy - 15, cx + 15, cy, cx - 10, cy + 15), color)
        elif que in ("ant", "sig"):
            k = 1 if que == "sig" else -1
            p.poligono((cx - 11 * k, cy - 11, cx + 7 * k, cy, cx - 11 * k, cy + 11), color)
            p.linea((cx + 10 * k, cy - 11, cx + 10 * k, cy + 11), color, 3)
        elif que == "mudo":
            p.poligono((cx - 16, cy - 5, cx - 9, cy - 5, cx - 1, cy - 12, cx - 1, cy + 12, cx - 9, cy + 5, cx - 16, cy + 5), color)
            if m["mudo"]:
                p.linea((cx + 5, cy - 6, cx + 16, cy + 6), color, 2)
                p.linea((cx + 16, cy - 6, cx + 5, cy + 6), color, 2)
            else:
                for r in (8, 14):
                    p.arco(cx, cy, r, -45, 45, color, 1.8)
        else:
            p.linea((cx - 9, cy, cx + 9, cy), color, 3)
            if que == "mas":
                p.linea((cx, cy - 9, cx, cy + 9), color, 3)
    v = m["volumen"]
    p.texto(392, cy + 3, "--" if v is None else str(v), titulo(23), C.EJE if m["mudo"] else C.TEXTO, "ms")
    p.texto(392, cy + 19, "vol.", letra(13), C.LINEA, "ms")


def tocar_musica(datos, pagina, x, y):
    """Toque en la franja de botones o controles rápidos. False si fue en otro lado."""
    if PAGINAS[pagina][1] is not pagina_musica:
        return False
    if MUSICA_EXTRA_Y[0] - 4 <= y <= MUSICA_EXTRA_Y[1] + 4 and x >= 134:
        for que, x0, x1 in MUSICA_EXTRA:
            if x0 - 2 <= x <= x1 + 2:
                datos.musica.hacer(que)
                return True
    if not BOTON_Y[0] - 2 <= y < 238:
        return False
    for que, x0, x1 in BOTONES:
        if x0 - 3 <= x <= x1 + 3:
            datos.musica.hacer(que)
    return True  # entre botones no cambia de página: sería un toque errado


def lugar_boton(i):
    x, y = 14 + i % 3 * 124, 44 + i // 3 * 97
    return x, y, x + 117, y + 91


def _icono_boton_especial(p, boton, cx, cy, color, activo):
    tipo = boton.get("tipo", "app")
    if tipo == "accion":
        act = boton.get("accion")
        if act == "micro":
            _icono_micro(p, cx, cy, activo, color, 1.35)
        elif act == "salida":
            p.poligono((cx - 16, cy - 5, cx - 8, cy - 5, cx, cy - 13, cx, cy + 13, cx - 8, cy + 5, cx - 16, cy + 5), color)
            for r in (8, 14):
                p.arco(cx + 1, cy, r, -45, 45, color, 2.0)
        elif act == "bloquear":
            p.caja(cx - 12, cy - 2, cx + 12, cy + 14, None, color, 2.2)
            p.arco(cx, cy - 2, 8, 180, 360, color, 2.2)
            p.circulo(cx, cy + 6, 2.5, color, None)
        elif act == "suspender":
            p.arco(cx, cy, 13, 35, 315, color, 2.4)
            p.arco(cx + 5, cy - 3, 10, 80, 260, color, 2.0)
        elif act == "captura":
            p.caja(cx - 14, cy - 9, cx + 14, cy + 11, None, color, 2.0)
            p.circulo(cx, cy + 1, 5.5, None, color, 2.0)
            p.linea((cx - 6, cy - 9, cx - 3, cy - 13, cx + 3, cy - 13, cx + 6, cy - 9), color, 2.0)
        elif act == "nomolestar":
            p.arco(cx, cy + 2, 11, 180, 360, color, 2.2)
            p.linea((cx - 13, cy + 6, cx + 13, cy + 6), color, 2.2)
            p.linea((cx - 11, cy - 11, cx + 11, cy + 11), color, 2.2)
        elif act == "tema_pc":
            p.circulo(cx, cy, 13, None, color, 2.2)
            p.arco(cx, cy, 7, -90, 90, color, 6)
    elif tipo == "comando":
        p.caja(cx - 16, cy - 12, cx + 16, cy + 12, None, color, 2.0)
        p.linea((cx - 9, cy - 4, cx - 3, cy + 1, cx - 9, cy + 6), color, 2.2)
        p.linea((cx + 1, cy + 6, cx + 10, cy + 6), color, 2.2)
    elif tipo == "webhook":
        p.poligono((cx + 3, cy - 15, cx - 9, cy + 2, cx - 1, cy + 2, cx - 4, cy + 15, cx + 10, cy - 2, cx + 1, cy - 2), color)


def _tiene_segunda_hoja():
    return any(CFG["botones"][6:12])


def pagina_botones(p, d, datos):
    p.zonas((5, 5, 475, PIE))
    dos = _tiene_segunda_hoja()
    hoja = getattr(datos.botones, "hoja", 0) if dos else 0
    encabezado = t("Abrir en la PC") + (f" · {t('hoja {} de {}').format(hoja + 1, 2)}" if dos else "")
    p.texto(14, 29, encabezado, titulo(19))
    # columna derecha: cambio de hoja (si hay 2), seguir y volver
    if dos:
        p.boton(392, 44, 466, 94, C.ACENTO, None, 1.4)
        p.texto(429, 70, f"{hoja + 1} / 2", titulo(18), C.ACENTO, "mm")
        p.boton(392, 102, 466, 172, C.LINEA, C.LINEA)
        p.linea((421, 114, 437, 130, 421, 146), C.BASE, 5)
        p.texto(429, 162, t("seguir"), titulo(15), C.BASE, "ms")
    else:
        p.boton(392, 44, 466, 172, C.LINEA, C.LINEA)
        p.linea((420, 78, 440, 100, 420, 122), C.BASE, 6)
        p.texto(429, 156, t("seguir"), titulo(17), C.BASE, "ms")
    p.boton(392, 180, 466, 232, None, C.BOTON if p.f == "bloques" else None)
    p.linea((433, 188, 424, 198, 433, 208), C.TEXTO, 3.5)
    p.texto(429, 226, t("volver"), titulo(14), C.TEXTO, "ms")
    lista = CFG["botones"][hoja * 6:(hoja + 1) * 6]
    for i, boton in enumerate(lista):
        if not boton:
            continue
        nombre = recortar(boton["nombre"], titulo(16), 108)
        x0, y0, x1, y1 = lugar_boton(i)
        estado = datos.botones.estado(boton)
        vivo_on, vivo_txt = datos.botones.estado_vivo(boton) if hasattr(datos.botones, "estado_vivo") else (False, "")
        falla = estado.startswith(("no", "fall"))
        fondo = C.AMBAR if (vivo_on and boton.get("accion") == "nomolestar") else C.ROJO if (vivo_on and boton.get("accion") == "micro") else None
        color = C.AMBAR if falla else C.ACENTO if estado else (C.BASE if fondo else C.LINEA)
        borde = C.AMBAR if falla else C.ACENTO if estado else (fondo or C.LINEA)
        estado_t = t(estado) if estado else (t(vivo_txt) if vivo_txt else "")
        p.boton(x0, y0, x1, y1, borde, fondo, 2.2 if (estado or fondo) else 1.2)
        cx = (x0 + x1) / 2
        if boton.get("tipo", "app") == "app":
            im = icono_programa(boton["acceso"], 48 * 4)
            if im:
                p.pegar(im, cx - 24, y0 + 10)
            else:
                p.circulo(cx, y0 + 34, 23)
                p.texto(cx, y0 + 35, nombre[0], titulo(26), C.TEXTO, "mm")
        else:
            _icono_boton_especial(p, boton, cx, y0 + 34, C.BASE if fondo else (C.ACENTO if estado else C.TEXTO), vivo_on)
        txt = estado_t or nombre
        col_txt = C.BASE if fondo else (color if estado else (C.ACENTO if vivo_txt else C.TEXTO))
        p.texto(cx, y0 + 79, recortar(txt, titulo(15), 110), entra(txt, 15, 111) if estado_t else titulo(16), col_txt, "ms")


def tocar_botones(datos, pagina, x, y):
    """Toque en la zona de botones. False para pasar de página; -1 para volver a la anterior."""
    if PAGINAS[pagina][1] is not pagina_botones or not 42 <= y < 234:
        return False
    dos = _tiene_segunda_hoja()
    if x > 384:
        if dos and y < 98:
            datos.botones.hoja = 1 - getattr(datos.botones, "hoja", 0)
            return True
        return -1 if y >= 178 else False
    hoja = getattr(datos.botones, "hoja", 0) if dos else 0
    lista = CFG["botones"][hoja * 6:(hoja + 1) * 6]
    for i, boton in enumerate(lista):
        x0, y0, x1, y1 = lugar_boton(i)
        if boton and x0 - 2 <= x <= x1 + 2 and y0 - 2 <= y <= y1 + 2:
            datos.botones.abrir(boton)
    return True


POMO_BTNS = (("alternar", 14, 178), ("reiniciar", 188, 326), ("siguiente", 336, 466))
POMO_BTN_Y = (164, 228)
POMO_PRESETS = ((5, 320, 52, 392, 95), (15, 398, 52, 466, 95), (25, 320, 102, 392, 145), (45, 398, 102, 466, 145))


def pagina_pomodoro(p, d, datos):
    st = datos.pomodoro.ver()
    p.zonas((5, 5, 310, 154), (310, 5, 475, 154), (5, 154, 475, PIE))
    fase_nom = {"trabajo": t("Trabajo"), "descanso": t("Descanso"), "largo": t("Descanso largo")}[st["fase"]]
    color_fase = C.ACENTO if st["fase"] == "trabajo" else C.AMBAR
    p.texto(16, 28, fase_nom, titulo(18), color_fase)
    p.texto(296, 28, t("ciclo {}").format(st["ciclo"]), letra(14), C.LINEA, "rs")
    seg = max(0, int(round(st["restante"])))
    reloj_txt = f"{seg // 60:02d}:{seg % 60:02d}"
    p.texto(158, 104, reloj_txt, entra(reloj_txt, 80, 276), C.TEXTO, "ms")
    pct = 100.0 * (1.0 - st["restante"] / max(1.0, st["total"]))
    p.barra(16, 128, 282, 11, pct, color_fase)

    # Presets rápidos (evitando el botón de girar arriba a la derecha)
    p.texto(320, 28, "Min.", titulo(15), C.LINEA)
    for mins, x0, y0, x1, y1 in POMO_PRESETS:
        sel = not st["activo"] and round(st["total"] / 60) == mins
        p.boton(x0, y0, x1, y1, C.ACENTO if sel else C.LINEA, None, 1.8 if sel else 1.0)
        p.texto((x0 + x1) / 2, (y0 + y1) / 2 + 1, f"{mins} m", titulo(17), C.ACENTO if sel else C.TEXTO, "mm")

    # Controles inferiores
    by0, by1 = POMO_BTN_Y
    bcy = (by0 + by1) / 2
    for acc, x0, x1 in POMO_BTNS:
        lleno = acc == "alternar" and st["activo"]
        col = C.BASE if lleno else C.TEXTO
        p.boton(x0, by0, x1, by1, color_fase if acc == "alternar" else C.LINEA, color_fase if lleno else None, 1.6 if acc == "alternar" else 1.2)
        etq = (t("Pausar") if st["activo"] else t("Iniciar")) if acc == "alternar" else t("Reiniciar") if acc == "reiniciar" else t("Siguiente")
        p.texto((x0 + x1) / 2, bcy + 1, etq, titulo(19), col, "mm")


def tocar_pomodoro(datos, pagina, x, y):
    if PAGINAS[pagina][1] is not pagina_pomodoro:
        return False
    if POMO_BTN_Y[0] - 4 <= y <= POMO_BTN_Y[1] + 4:
        for acc, x0, x1 in POMO_BTNS:
            if x0 - 2 <= x <= x1 + 2:
                getattr(datos.pomodoro, acc)()
                return True
    for mins, x0, y0, x1, y1 in POMO_PRESETS:
        if x0 - 2 <= x <= x1 + 2 and y0 - 2 <= y <= y1 + 2:
            datos.pomodoro.preset(mins)
            return True
    return False


def tocar_modelo(datos, pagina, x, y):
    """Abre la cámara/controles de una impresora al tocarla; dentro maneja luz, vista, pausa y volver."""
    imp = datos.impresoras
    if PAGINAS[pagina][1] is not pagina_impresoras:
        return False
    if imp.elegida is not None and imp.elegida < len(imp.lista):
        q = imp.lista[imp.elegida]
        v = q.ver()
        if x >= 386 and 50 <= y < 236:
            if y < 96:
                if hasattr(q, "alternar_luz"):
                    q.alternar_luz()
                imp.confirmar_pausa = 0.0
                return True
            if y < 142:
                imp.vista = "modelo" if getattr(imp, "vista", "camara") == "camara" else "camara"
                if imp.vista == "modelo" and hasattr(q, "camara"):
                    q.camara.cerrar()
                imp.confirmar_pausa = 0.0
                return True
            if y < 190:
                if v["conectada"] and v["codigo"] in ("RUNNING", "PAUSE") and hasattr(q, "pausar_o_seguir"):
                    ahora = time.monotonic()
                    if ahora < getattr(imp, "confirmar_pausa", 0.0):
                        q.pausar_o_seguir()
                        imp.confirmar_pausa = 0.0
                    else:
                        imp.confirmar_pausa = ahora + 5.0
                return True
            # Volver
            imp.elegida = None
            imp.confirmar_pausa = 0.0
            if hasattr(imp, "cerrar_camaras"):
                imp.cerrar_camaras()
            return True
        if time.monotonic() < getattr(imp, "confirmar_pausa", 0.0):
            imp.confirmar_pausa = 0.0
            return True
        imp.elegida = None
        if hasattr(imp, "cerrar_camaras"):
            imp.cerrar_camaras()
        return True
    i = 0 if y < 121 else 1
    if x <= 145 and y < 238 and i < len(imp.lista):
        imp.elegida = i
        imp.vista = "camara"
        imp.confirmar_pausa = 0.0
        return True
    return False


PAGINAS = (("Computadora", pagina_sistema), ("Mis IAs", pagina_ias), ("Impresoras", pagina_impresoras),
           ("Programas", pagina_procesos), ("Reloj", pagina_reloj), ("Música", pagina_musica), ("Botones", pagina_botones),
           ("Pomodoro", pagina_pomodoro), ("Juego", pagina_juego))
JUEGO = len(PAGINAS) - 1  # solo entra en la vuelta mientras se juega


def vuelta(d):
    """Páginas que se recorren, en el orden elegido en la app."""
    return [CLAVES.index(k) for k in CFG["paginas"]] + ([JUEGO] if d["juego"] and CFG["juego"] else [])


def pasar(pagina, k, d):
    v = vuelta(d)
    return v[(v.index(pagina) + k) % len(v)] if pagina in v else v[0]


def dibujar(d, datos, pagina=0, boton=False):
    nombre, hacer = PAGINAS[pagina]
    p = Plano(boton)
    celdas = hacer(p, d, datos)  # la página puede traer su propio rótulo
    n, v = datetime.now(), vuelta(d)
    cual = v.index(pagina) + 1 if pagina in v else 1
    lamina = (0, t("lámina {} de {}" if C.formato == "plano" else "página {} de {}").format(cual, len(v)), letra(14), C.LINEA)
    if not celdas:
        celdas = [(87, n.strftime("%H:%M"), titulo(20), C.TEXTO), (158, t(nombre), titulo(16), C.TEXTO),
                  (110, fecha_corta(n), entra(fecha_corta(datetime(2026, 12, 30)), 14, 98, letra), C.LINEA), lamina]
    elif hacer is pagina_reloj:
        celdas.append(lamina)
    p.rotulo(celdas)
    return p.lista()


class Dibujos:
    """Le manda al Pad los colores y el brillo elegidos, para el reloj que muestra solo."""

    def __init__(self, ssh):
        self.ssh, self.campana, self.pedido = ssh, threading.Event(), None
        threading.Thread(target=self._bucle, daemon=True).start()

    def revisar(self):
        self.pedido = json.loads(json.dumps(leer_config()))
        self.campana.set()

    def _bucle(self):
        while True:
            self.campana.wait()
            self.campana.clear()
            cfg = self.pedido
            for intento in range(5):
                try:
                    self._mandar(cfg)
                    break
                except (OSError, subprocess.SubprocessError) as e:
                    print("dibujos del Pad:", e, flush=True)
                    if self.campana.wait(20 * (intento + 1)):
                        break

    def _mandar(self, cfg):
        base = "/usr/data/nebula/nebula_dibujos"
        r = subprocess.run(self.ssh + [f"cat {base}.id 2>/dev/null; [ -d /usr/data/nebula ]"], capture_output=True, text=True, timeout=20)
        if r.returncode == 1:
            return  # el Pad no tiene el panel instalado
        if r.returncode:
            raise OSError("el Pad no responde")
        nuevo = identidad(cfg)
        if r.stdout.strip() == nuevo:
            return
        # en otro proceso: así no cambia los colores que está usando el panel
        with tempfile.TemporaryDirectory() as t:
            zip_ = Path(t) / "d.zip"
            subprocess.run([sys.executable, str(Path(__file__).with_name("nebula_plano.py")), str(zip_), json.dumps(cfg)], check=True, timeout=60)
            subprocess.run(self.ssh + [f"cat > {base}.nuevo && mv {base}.nuevo {base}.zip && echo {nuevo} > {base}.id"],
                           input=zip_.read_bytes(), check=True, timeout=40)
        print("Colores y brillo enviados al Pad.", flush=True)


def base_ssh(host, clave):
    return ["ssh", "-i", os.path.expanduser(clave), "-o", "IdentitiesOnly=yes", "-o", "BatchMode=yes",
           "-o", "ConnectTimeout=8", "-o", "ServerAliveInterval=5", "-o", "LogLevel=ERROR", f"root@{host}"]


# Si el reloj que corre en el Pad es de otra versión, lo cierra para usar la nueva.
ACTUALIZAR = """cd /tmp
if [ -f nebula_reloj.pid ] && ! cmp -s nebula_reloj.nuevo nebula_reloj.py; then
  kill $(cat nebula_reloj.pid); n=0
  while [ -f nebula_reloj.pid ] && [ $n -lt 10 ]; do sleep 1; n=$((n+1)); done
fi
mv nebula_reloj.nuevo nebula_reloj.py && python3 nebula_reloj.py"""


def conectar_reloj(host, clave, primera, girar):
    """Usa nebula_reloj.py, que sigue corriendo en el Pad aunque la PC se vaya."""
    ssh = base_ssh(host, clave)
    # 0: instalado y activo; 3: instalado pero todavía no abrió; 1: sin instalar
    r = subprocess.run(ssh + ["[ -f /tmp/nebula_fijo.pid ] && exit 0; [ -d /usr/data/nebula ] && exit 3; exit 1"],
                       timeout=25).returncode
    if r not in (0, 1):
        raise OSError("el panel del Pad está arrancando" if r == 3 else "el Pad no responde")
    if r == 0:
        if girar and primera:
            print("Con el panel instalado se gira con el botón de la pantalla.")
    elif primera:
        if not Path(__file__).with_name("nebula_dibujos.zip").exists():
            subprocess.run([sys.executable, str(Path(__file__).with_name("nebula_plano.py"))], check=True, timeout=60)
        for archivo, destino in ((Path(__file__).with_name("nebula_reloj.py"), "/tmp/nebula_reloj.nuevo"),
                                 (Path(__file__).with_name("nebula_clima.py"), "/tmp/nebula_clima.py"),
                                 (Path(__file__).with_name("nebula_local.py"), "/tmp/nebula_local.py"),
                                 (Path(__file__).with_name("nebula_dibujos.zip"), "/tmp/nebula_dibujos.zip")):
            subprocess.run(ssh + [f"cat > {destino}"], input=archivo.read_bytes(), check=True, timeout=25)
        marca = "touch" if girar else "ls"  # sin --girar queda como estaba
        subprocess.run(ssh + [f"{marca} /tmp/nebula_girar >/dev/null 2>&1\n{ACTUALIZAR}"], check=True, timeout=30)
    else:
        r = subprocess.run(ssh + ["test -f /tmp/nebula_reloj.pid"], timeout=25).returncode
        if r == 1:
            raise SystemExit("El reloj del Pad se cerró. Ejecutá de nuevo el programa para volver a mostrarlo.")
        if r:
            raise OSError("el Pad no responde")
    return subprocess.Popen(ssh[:-1] + ["-W", "127.0.0.1:7777", ssh[-1]],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def conectar(host, clave):
    ssh = base_ssh(host, clave)
    receptor = Path(__file__).with_name("nebula_receptor.py").read_bytes()
    subprocess.run(ssh + ["cat > /tmp/nebula_receptor.py"], input=receptor, check=True, timeout=25)
    return subprocess.Popen(ssh + ["exec python3 /tmp/nebula_receptor.py"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)


def dibujar_permiso(aviso, cuantos):
    p = Plano()
    dibujar_aviso(p, aviso, cuantos)
    return p.lista()


def enviar(con, imagen, girar):
    imagen = calibrar_pad(imagen)
    if girar:
        imagen = imagen.transpose(Image.Transpose.ROTATE_180)
    z = zlib.compress(imagen.convert("RGBA").tobytes("raw", "BGRA"), 6)
    con.stdin.write(struct.pack("!I", len(z)) + z)
    con.stdin.flush()


def esperar_toques(con, segundos, campana=None):
    """Lista de eventos ('T', x, y) o ('S', dir), o None si pasó el tiempo. Vuelve antes si suena la campana."""
    listos = select.select([con.stdout] + ([campana] if campana else []), [], [], max(0, segundos))[0]
    if campana in listos:
        os.read(campana, 64)
    if con.stdout not in listos:
        return [] if listos else None
    datos = os.read(con.stdout.fileno(), 256)
    if not datos:
        raise OSError("se cerró la conexión")
    *lineas, con.resto = (getattr(con, "resto", b"") + datos).split(b"\n")
    eventos = []
    for x in lineas:
        p = x.split()
        if not p:
            continue
        if p[0] == b"S" and len(p) >= 2:
            eventos.append(("S", p[1].decode(errors="ignore")))
        elif len(p) == 3:
            try:
                eventos.append(("T", int(p[1]), int(p[2])))
            except ValueError:
                eventos.append(("T", -1, -1))
        else:
            eventos.append(("T", -1, -1))
    return eventos


def cerrar(con):
    try:
        con.stdin.close()  # el receptor ve el fin y restaura la interfaz
    except OSError:
        pass
    try:
        con.wait(10)
    except subprocess.TimeoutExpired:
        con.terminate()


def terminar(*_):
    raise KeyboardInterrupt


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default=None)
    ap.add_argument("--clave", default="~/.ssh/nebula_pad")
    ap.add_argument("--cada", type=float, default=1.0, help="segundos entre cuadros")
    ap.add_argument("--vista", help="guardar una imagen y salir")
    ap.add_argument("--pagina", type=int, choices=range(len(PAGINAS)), help="página inicial")
    ap.add_argument("--reloj", action="store_true", help="dejar un reloj propio en el Pad")
    ap.add_argument("--girar", action="store_true", help="dar vuelta la imagen 180°")
    a = ap.parse_args()
    vigia = Vigia()
    vigia.cambio()
    host_actual = a.host or CFG["pad"]["ip"] or PAD
    pagina = a.pagina if a.pagina is not None else vuelta(dict(juego=None))[0]
    datos = Datos()
    if a.vista:
        for _ in range(8):
            time.sleep(0.5)
            d = datos.tomar()
        dibujar(d, datos, pagina, a.reloj).save(a.vista)
        return
    signal.signal(signal.SIGTERM, terminar)
    dibujos = Dibujos(base_ssh(host_actual, a.clave)) if a.reloj else None
    con, primera, fallos = None, True, 0
    jugando, anterior = False, pagina
    permisos = Permisos(CFG["avisos_escritorio"]) if a.reloj else None
    if permisos:
        datos.impresoras.avisar = permisos.impresora
        datos.pomodoro.avisar = lambda fase: permisos.general(
            t("Pomodoro terminado"),
            [t("Hora de descansar") if fase == "trabajo" else t("Hora de volver al trabajo")],
            pie="Pomodoro", dura=45, tono="ambar" if fase == "trabajo" else "acento", origen="Pomodoro")
        datos.calendario.avisar = lambda ev: permisos.general(
            t("Calendario"),
            [ev["titulo"], t("Empieza en {}").format(lapso(max(60, ev["inicio"] - time.time())))],
            pie="Calendario", dura=60, tono="acento", origen=datetime.fromtimestamp(ev["inicio"]).strftime("%H:%M"))
    ultimo_uso = time.monotonic()
    try:
        while True:
            try:
                con = conectar_reloj(host_actual, a.clave, primera, a.girar) if a.reloj else conectar(host_actual, a.clave)
                primera, fallos = False, 0
                print("Conectado al Pad. Ctrl+C para salir.", flush=True)
                if dibujos:
                    dibujos.revisar()
                while True:
                    proximo = time.monotonic() + max(a.cada, 0.2)
                    d = datos.tomar()
                    datos.pomodoro.ver()
                    if vigia.cambio():
                        print("Configuración nueva.", flush=True)
                        datos.impresoras.elegida = None
                        datos.aplicar_config()
                        if permisos:
                            permisos.avisos_escritorio = CFG["avisos_escritorio"]
                        nuevo_host = a.host or CFG["pad"]["ip"] or PAD
                        if nuevo_host != host_actual:
                            host_actual = nuevo_host
                            if dibujos:
                                dibujos.ssh = base_ssh(host_actual, a.clave)
                            raise OSError("cambió la IP del Pad")
                        if dibujos:
                            dibujos.revisar()
                        if pagina not in vuelta(d):
                            pagina = vuelta(d)[0]
                    if permisos:
                        while not permisos.ordenes.empty():
                            orden_rem = permisos.ordenes.get_nowait()
                            if orden_rem.get("control") == "pagina":
                                pid_str = orden_rem.get("pagina")
                                if pid_str == "juego":
                                    pagina = JUEGO
                                elif pid_str in CLAVES:
                                    pagina = CLAVES.index(pid_str)
                                ultimo_uso = time.monotonic() + max(15, CFG["rotacion"])
                    if bool(d["juego"] and CFG["juego"]) != jugando:
                        jugando = not jugando
                        if jugando:
                            anterior, pagina = pagina, JUEGO
                        elif pagina == JUEGO:
                            pagina = anterior if anterior in vuelta(d) else vuelta(d)[0]
                    # Auto-rotación opcional (modo carrusel)
                    rot = CFG["rotacion"]
                    viendo_cam = PAGINAS[pagina][1] is pagina_impresoras and datos.impresoras.elegida is not None
                    if not viendo_cam and hasattr(datos.impresoras, "cerrar_camaras"):
                        datos.impresoras.cerrar_camaras()
                    if rot >= 5 and pagina != JUEGO and not viendo_cam and not (permisos and permisos.actual()) and time.monotonic() - ultimo_uso >= rot:
                        pagina = pasar(pagina, 1, d)
                        ultimo_uso = time.monotonic()
                    girar = a.girar and not a.reloj  # en modo reloj la imagen la gira el Pad

                    def mostrar():
                        """Muestra el aviso pendiente o la página; devuelve el aviso que quedó en pantalla."""
                        aviso = permisos and permisos.actual()
                        if aviso:
                            enviar(con, dibujar_permiso(aviso, len(permisos.pendientes)), girar)
                            aviso.visto = aviso.visto or time.monotonic()
                        else:
                            enviar(con, dibujar(d, datos, pagina, a.reloj), girar)
                        return aviso

                    en_pantalla = mostrar()
                    while (falta := proximo - time.monotonic()) > 0:
                        toques = esperar_toques(con, falta, permisos and permisos.lector)
                        if toques is None:
                            break
                        if permisos:
                            while not permisos.ordenes.empty():
                                orden_rem = permisos.ordenes.get_nowait()
                                if orden_rem.get("control") == "pagina":
                                    pid_str = orden_rem.get("pagina")
                                    if pid_str == "juego":
                                        pagina = JUEGO
                                    elif pid_str in CLAVES:
                                        pagina = CLAVES.index(pid_str)
                                    ultimo_uso = time.monotonic() + max(15, CFG["rotacion"])
                        for ev in toques:
                            ultimo_uso = time.monotonic() + max(15, CFG["rotacion"])
                            if en_pantalla:
                                permisos.tocar(en_pantalla)
                            elif ev[0] == "S":
                                if ev[1] == "L":
                                    pagina = pasar(pagina, 1, d)
                                elif ev[1] == "R":
                                    pagina = pasar(pagina, -1, d)
                            else:
                                _, x, y = ev
                                r = next((r for f in (tocar_modelo, tocar_reloj, tocar_musica, tocar_botones, tocar_pomodoro) if (r := f(datos, pagina, x, y))), 0)
                                if r is not True:  # 0: siguiente; -1: anterior
                                    pagina = pasar(pagina, r or 1, d)
                        en_pantalla = mostrar()  # enseguida, sin esperar la próxima medición
            except (OSError, subprocess.SubprocessError) as e:
                print(f"Sin conexión con el Pad ({e}); reintento en {min(30, 5 + 5 * fallos)} s", file=sys.stderr, flush=True)
                if con:
                    cerrar(con)
                    con = None
                time.sleep(min(30, 5 + 5 * fallos))  # con el Pad apagado, cada 30 s
                fallos += 1
    except KeyboardInterrupt:
        print("Cerrando; el Pad queda con el reloj." if a.reloj else "Cerrando; vuelve la interfaz de Creality.")
    finally:
        if con:
            cerrar(con)


if __name__ == "__main__":
    main()
