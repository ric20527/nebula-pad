#!/usr/bin/env python3
"""Ayudante de la app Nebula: recibe pedidos en JSON, uno por renglón, y contesta igual.

Dibuja con el mismo código que el panel, con datos de ejemplo, así lo que se ve en la app es lo que muestra el Pad.
"""
import base64, glob, io, json, locale, math, os, sys, time
from collections import namedtuple
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw

import nebula_botones, nebula_clima, nebula_config, nebula_idioma, nebula_panel, nebula_permisos, nebula_plano, nebula_sensores
from nebula_idioma import t

try:
    import gi
    try:
        gi.require_version("GioUnix", "2.0")
        from gi.repository.GioUnix import DesktopAppInfo
    except (ImportError, ValueError):
        from gi.repository.Gio import DesktopAppInfo
except ImportError:
    pass  # sin nombres traducidos

G = 1024 ** 3
Ram = namedtuple("Ram", "total available percent")
NOMBRES = dict(zip(nebula_config.PAGINAS, (n for n, _ in nebula_panel.PAGINAS)))
ACCIONES_INFO = (
    ("micro", "Micrófono"), ("salida", "Audio"), ("bloquear", "Bloquear"),
    ("suspender", "Suspender"), ("captura", "Captura"), ("nomolestar", "No molestar"), ("tema_pc", "Tema PC"),
)


def onda(base, alto, n=60, f=1.0):
    return [max(0, base + alto * (math.sin(i * .31 * f) + .6 * math.sin(i * .83 * f + 1)) / 1.6) for i in range(n)]


def pieza_ejemplo():
    """Un engranaje inclinado, para las impresoras."""
    im = Image.new("RGBA", (400, 300))
    g = ImageDraw.Draw(im)
    for z in range(46, -1, -2):
        p = []
        for i in range(96):
            a, r = 2 * math.pi * i / 96, 150 if i % 8 < 4 else 122
            p.append((200 + r * math.cos(a), 118 + z + r * .55 * math.sin(a)))
        t_c = 235 if z == 0 else 120 - z
        g.polygon(p, fill=(t_c, t_c, t_c, 255))
    g.ellipse((150, 90, 250, 146), fill=(70, 70, 70, 255))
    return im


class Ejemplo:
    """Lo mismo que nebula_panel.Datos, inventado, en el idioma que se esté usando."""

    def __init__(self):
        ahora = self.ahora = time.time()
        self.hist = dict(cpu=onda(38, 22), gpu=onda(55, 30, f=.7), baja=onda(4e6, 3.5e6), sube=onda(9e5, 7e5, f=1.4))
        dia = 86400
        q = [("5 h", 42, ahora + 9000), ("Sem.", 68, ahora + 3 * dia)]
        ias = dict(claude=dict(activas=1, salida=184e3, entrada=9e6, ultima=ahora), cuota_claude=dict(limites=q, motivo="", medido=ahora - 60),
                   codex=dict(activas=0, limites=[("5 h", 12, ahora + 14000), ("Sem.", 31, ahora + 5 * dia)], medido=ahora - 600),
                   antigravity=dict(abierta=True, ultima=ahora - 300),
                   cuota_antigravity=dict(limites=[("Gemini", {"5 h": (20, ahora + 7000), "Sem.": (35, ahora + 4 * dia)}),
                                                   ("Claude", {"5 h": (84, ahora + 5000), "Sem.": (50, ahora + 4 * dia)})], medido=ahora - 90),
                   qwen=dict(estado="listo", modelo="Qwen3 Coder", velocidad=47, total=52e3))

        class Ias:
            datos = ias

        class Clima:
            def actual(self):
                return 24, 2, True, 16, 29, 20

            def pronostico(self):
                hoy = datetime.now().date()
                dias = [((hoy + timedelta(days=i)).isoformat(), c, mn, mx, ll)
                        for i, (c, mn, mx, ll) in enumerate(((1, 15, 28, 10), (61, 14, 23, 70), (2, 16, 26, 20)), 1)]
                horas = [("15:00", 26, 1, True, 10), ("18:00", 24, 2, True, 20), ("21:00", 19, 3, False, 35), ("00:00", 17, 61, False, 60)]
                return dias, horas

        class Musica:
            def ver(self):
                return dict(suena=True, titulo=t("Canción de ejemplo"), artista=t("Artista"), programa="Spotify", pos=83, largo=214,
                            ant=True, sig=True, pausa=True, tapa=None, volumen=64, mudo=False,
                            mic_mudo=False, salida="HDMI", salidas=2, reproductores=2)

        class Botones:
            hoja = 0

            def estado(self, boton):
                return ""

            def estado_vivo(self, boton):
                if isinstance(boton, dict) and boton.get("tipo") == "accion":
                    if boton.get("accion") == "micro":
                        return False, ""
                    if boton.get("accion") == "salida":
                        return False, "HDMI"
                    if boton.get("accion") == "tema_pc":
                        return True, "oscuro"
                return False, ""

        class Pomodoro:
            def ver(self):
                cfg = nebula_config.CFG.get("pomodoro") or {}
                tot = int(cfg.get("trabajo", 25)) * 60
                return dict(fase="trabajo", restante=tot * 0.68, total=tot, activo=True, ciclo=2, terminado=False)

        class Calendario:
            def proximos(self, n=3):
                return [dict(uid="1", inicio=ahora + 3600, fin=ahora + 5400, titulo=t("Reunión de ejemplo"), todo_dia=False)][:n]

            def proximo(self):
                return None

        class Impresora:
            imagen = pieza_ejemplo()

            def __init__(self, **k):
                self.v = dict(dict(nombre=t("Impresora {}").format(1), conectada=True, estado="imprimiendo", codigo="RUNNING", activa=True, archivo=t("Engranaje"),
                                   pct=62, falta=4980, termina=ahora + 4980, capa=118, capas=190, boquilla=220, cama=60, luz=True), **k)

            def ver(self):
                return self.v

        class Impresoras:
            elegida = None
            vista = "camara"
            confirmar_pausa = 0.0
            lista = [Impresora(), Impresora(nombre=t("Impresora {}").format(2), estado="terminó", codigo="FINISH", activa=False, pct=100, falta=0, capa=80, capas=80, luz=False)]

        self.ias, self.clima, self.musica, self.botones, self.impresoras = Ias, Clima(), Musica(), Botones(), Impresoras
        self.pomodoro, self.calendario, self.reloj_vista = Pomodoro(), Calendario(), 1

    def procesos(self):
        return [("firefox", 6.2, 2.1 * G), ("claude", 4.1, 1.2 * G), ("steam", 2.4, .8 * G), ("gnome-shell", 1.6, .5 * G), ("code", 1.1, .9 * G), ("spotify", .7, .4 * G)]

    def medidas(self):
        juego = dict(nombre=t("Juego de ejemplo"), desde=self.ahora - 2900, fps=118.0, bajo=87, hist=onda(112, 16), gpu_w=214, gpu_mhz=2840, cpu_mhz=4700)
        return dict(cpu=37.0, cpu_t=58.0, gpu=64, gpu_t=61.0, gpu_w=148.0, gpu_w_cap=300.0, fan_rpm=1420, fan_pct=47.0,
                    ram=Ram(32 * G, 18.6 * G, 42.0), baja=4.2e6, sube=8.6e5,
                    discos=[(t("Sistema"), 46.0, 304e9), (t("Datos"), 71.0, 580e9)], vram=[7.4 * G, 16 * G], juego=juego)


def png(im, ancho=None):
    if ancho:
        im = im.resize((ancho, round(im.height * ancho / im.width)), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "PNG", compress_level=3)
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


class Ayudante:
    def __init__(self):
        self.ejemplos = {}  # idioma -> (datos, medidas)

    def _dibujar(self, cfg, pagina, hoja_botones=0):
        cfg = nebula_config.revisar(cfg)
        nebula_config.usar(cfg)
        if cfg["idioma"] not in self.ejemplos:
            e = Ejemplo()
            self.ejemplos[cfg["idioma"]] = e, e.medidas()
        datos, medidas = self.ejemplos[cfg["idioma"]]
        datos.botones.hoja = 1 if hoja_botones else 0
        i = nebula_panel.JUEGO if pagina == "juego" else nebula_config.PAGINAS.index(pagina)
        d = medidas if pagina == "juego" else dict(medidas, juego=None)
        return nebula_panel.dibujar(d, datos, i, True)

    def info(self, p):
        c = nebula_config.leer()
        idioma = p.get("idioma")  # solo viene cuando se elige uno; la primera vez la ventana todavía no lo sabe
        nebula_idioma.usar(idioma if idioma in nebula_idioma.IDIOMAS else c["idioma"])
        return dict(
            idioma=idioma, juego=t("Juego"),
            idiomas=[dict(id=k, nombre=n) for k, n in nebula_idioma.IDIOMAS.items()],
            temas=[dict(id=k, nombre=t(v[0]), colores=v[1:]) for k, v in nebula_plano.TEMAS.items()],
            formatos=[dict(id=k, nombre=t(n), detalle=t(detalle), tema=dict(laboratorio="laboratorio", bloques="vivo", diario="crema", retro="ambar", cristal="nord", cabina="oceano", tablero="ciber").get(k)) for k, (n, detalle) in nebula_plano.FORMATOS.items()],
            paginas=[dict(id=k, nombre=t(n)) for k, n in NOMBRES.items()],
            acciones=[dict(id=k, nombre=t(n)) for k, n in ACCIONES_INFO],
            config=c, defecto=nebula_config.DEFECTO)

    def vista(self, p):
        return png(self._dibujar(p["config"], p["pagina"], p.get("hoja", 0)))

    def miniatura(self, p):
        return png(self._dibujar(p["config"], p["pagina"]), 300)

    def programas(self, _):
        r = {}
        for c in nebula_botones.ACCESOS:
            for ruta in sorted(glob.glob(str(c / "*.desktop"))):
                archivo = os.path.basename(ruta)
                if archivo in r:
                    continue
                a = nebula_botones.acceso(archivo) or {}
                if a.get("Type", "Application") != "Application" or not a.get("Exec") or "true" in (a.get("NoDisplay", "").lower(), a.get("Hidden", "").lower()):
                    r[archivo] = None  # tapa al que esté más abajo, como en el menú
                    continue
                r[archivo] = dict(acceso=archivo, nombre=self._nombre(ruta) or a.get("Name", archivo))
        return sorted((v for v in r.values() if v), key=lambda v: v["nombre"].lower())

    @staticmethod
    def _nombre(ruta):
        """El nombre que muestra el menú, en el idioma de la PC."""
        try:
            return DesktopAppInfo.new_from_filename(ruta).get_display_name()
        except (NameError, TypeError, AttributeError):
            return None

    def icono(self, p):
        im = nebula_botones.icono(p["acceso"], 96)
        return png(im.convert("RGBA")) if im else None

    def guardar(self, p):
        return nebula_config.guardar(p["config"])

    def buscar_ciudad(self, p):
        texto = str(p.get("texto") or "").strip()
        return nebula_clima.buscar_ciudad(texto) if len(texto) >= 2 else []

    def detectar_mac(self, _):
        return nebula_sensores.detectar_mac()

    def ir_pagina(self, p):
        return nebula_permisos.enviar_mensaje(dict(control="pagina", pagina=p.get("pagina")))

    def probar_aviso(self, p):
        return nebula_permisos.enviar_mensaje(dict(tipo="aviso", titulo=t("Aviso"), texto=p.get("texto") or "Nebula Pad", dura=15, origen="Nebula"))


def main():
    try:
        locale.setlocale(locale.LC_MESSAGES, "")  # nombres de programas en el idioma de la PC
    except locale.Error:
        pass
    a = Ayudante()
    salida = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)  # si algo imprime, que no se mezcle con las respuestas
    permitidos = ("info", "vista", "miniatura", "programas", "icono", "guardar", "buscar_ciudad", "detectar_mac", "ir_pagina", "probar_aviso")
    for renglon in sys.stdin:
        try:
            p = json.loads(renglon)
            if p["que"] not in permitidos:
                raise ValueError("pedido desconocido")
            r = dict(bien=getattr(a, p["que"])(p))
        except Exception as e:
            r = dict(error=f"{type(e).__name__}: {e}")
        salida.write(json.dumps(r, ensure_ascii=False) + "\n")
        salida.flush()


if __name__ == "__main__":
    main()
