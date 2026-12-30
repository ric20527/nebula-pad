#!/usr/bin/env python3
"""Estilo "plano técnico" del panel: colores, letras y herramientas de dibujo.

Se dibuja a 4x y se reduce, para que líneas y letras queden suaves. Ejecutado solo, genera
nebula_dibujos.zip: el fondo, los íconos y las letras que usa el reloj propio del Pad.
"""
import colorsys, hashlib, io, json, math, sys, zipfile
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

from nebula_idioma import DIAS, MESES, fecha_larga, textos

W, H, S = 480, 272, 4
VERSION = 4  # subirla si cambia el contenido de nebula_dibujos.zip
UBUNTU = "/usr/share/fonts/truetype/ubuntu/UbuntuSans[wdth,wght].ttf"
MONO = "/usr/share/fonts/truetype/ubuntu/UbuntuSansMono[wght].ttf"
MONO_ANGOSTA = "/usr/share/fonts/truetype/ubuntu/UbuntuMono[wght].ttf"
ANGOSTA = "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-%s.ttf"
PIE = 238  # desde acá, el rótulo

# id: (nombre, fondo, líneas y texto secundario, texto, acento, aviso, alarma)
TEMAS = {
    "plano": ("Plano azul", "#072850", "#bedef2", "#f4fafe", "#00befa", "#ffc440", "#ff8070"),
    "noche": ("Noche", "#0a0c12", "#a3aec4", "#f5f7ff", "#8b9cff", "#ffc857", "#ff6f7d"),
    "grafito": ("Grafito", "#1b1b1d", "#b9b4aa", "#fbf8f2", "#ff8a4c", "#ffd45e", "#ff6b6b"),
    "bosque": ("Bosque", "#0a2620", "#b0d6c4", "#f0fbf5", "#4fe39a", "#ffcf56", "#ff8272"),
    "terminal": ("Fósforo", "#030d06", "#58c27a", "#a8ffc0", "#2bff7e", "#ffe14d", "#ff7b5c"),
    "vino": ("Vino", "#2c0c1b", "#e6bccb", "#fff3f7", "#ff6f9f", "#ffc861", "#ff9a5a"),
    "atardecer": ("Atardecer", "#25163c", "#d9c2ee", "#fdf6ff", "#ff9b5e", "#ffdc6b", "#ff6d86"),
    "negro": ("Blanco y negro", "#000000", "#b8b8b8", "#ffffff", "#ffffff", "#ffc440", "#ff7060"),
    "laboratorio": ("Laboratorio", "#374848", "#c6c7b8", "#f1e9d9", "#ff8a78", "#ffc65c", "#ff9d8c"),
    "vivo": ("Colores vivos", "#1a1726", "#d6d1e4", "#fffaf0", "#ff6a4a", "#ffc23d", "#ff7f8f"),
    "papel": ("Papel", "#f3eee2", "#4a586b", "#17202e", "#0068b8", "#a85f00", "#c2302a"),
    "ambar": ("Ámbar CRT", "#080300", "#e8a038", "#ffe4a8", "#ff8c00", "#ffc400", "#ff2a00"),
    "nord": ("Ártico", "#0b131d", "#94b4d4", "#f2f7fc", "#28d4ff", "#ffb703", "#ff2e4c"),
    "ciber": ("Ciberpunk", "#05020c", "#b99eff", "#f7f2ff", "#00f2ff", "#ff0080", "#ff1744"),
    "oceano": ("Océano", "#020f15", "#7ec8db", "#ebfcff", "#00f0c2", "#ffbe0b", "#ff2a55"),
    "crema": ("Arena", "#ede2cc", "#574835", "#140f0a", "#cc3300", "#a66300", "#c41e1e"),
}
# id: (nombre, descripción)
FORMATOS = {
    "plano": ("Plano técnico", "Papel milimetrado, cotas y barras rayadas"),
    "tarjetas": ("Tarjetas", "Bloques redondeados y barras llenas"),
    "minimo": ("Minimalista", "Sin marcos, números grandes y líneas finas"),
    "consola": ("Consola", "Letra de terminal y barras de bloques"),
    "neon": ("Neón", "Trazos que brillan sobre fondo oscuro"),
    "laboratorio": ("Laboratorio", "Relojes de aguja y reglas graduadas"),
    "bloques": ("Bloques de color", "Colores plenos y números enormes"),
    "cabina": ("Cabina HUD", "Miras en las esquinas y diales tácticos"),
    "retro": ("VFD Retro", "Vúmetros de LEDs y barras escalonadas"),
    "diario": ("Editorial", "Estilo impreso suizo con filetes dobles"),
    "cristal": ("Cristal", "Tarjetas suaves, brillo sutil y píldoras"),
    "tablero": ("Tablero", "Tacómetros deportivos con zona roja"),
}
BLOQUES = {"vivo": ("#dd4227", "#cf8404", "#0e9176", "#3f3f9c", "#5f57bd")}  # los demás salen del acento


class _Colores:
    """Los colores en uso. Cambian con aplicar()."""


C = _Colores()


def _rgb(h):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def mezcla(a, b, q):
    return tuple(round(x + (y - x) * q) for x, y in zip(a, b))


def luz(c):
    """Luminancia relativa, de 0 a 1 (WCAG)."""
    r, g, b = ((v / 255 / 12.92) if v <= 10 else ((v / 255 + .055) / 1.055) ** 2.4 for v in c)
    return .2126 * r + .7152 * g + .0722 * b


def contraste(a, b):
    a, b = sorted((luz(a), luz(b)))
    return (b + .05) / (a + .05)


def _legible_sobre(color, fondo, minimo):
    """Aclara u oscurece el color hasta que se lea sobre ese fondo."""
    punta = (255, 255, 255) if luz(fondo) < .18 else (0, 0, 0)
    for i in range(21):
        c = mezcla(color, punta, i / 20)
        if contraste(c, fondo) >= minimo:
            return c
    return punta


def _vivo(color):
    """El mismo tono, bien saturado (los grises quedan grises)."""
    h, s, v = colorsys.rgb_to_hsv(*(x / 255 for x in color))
    return tuple(round(x * 255) for x in colorsys.hsv_to_rgb(h, max(s, .86) if s > .15 else s, v))


def colores(tema, formato, propio=None):
    if tema == "propio":
        f = _rgb(propio["fondo"])
        punta = (255, 255, 255) if luz(f) < .18 else (0, 0, 0)
        claros = TEMAS["plano" if punta[0] else "papel"]
        v = [f, _legible_sobre(mezcla(f, punta, .72), f, 5), mezcla(f, punta, .96), _legible_sobre(_rgb(propio["acento"]), f, 4),
             _legible_sobre(_rgb(claros[5]), f, 4), _legible_sobre(_rgb(claros[6]), f, 4)]
    else:
        v = [_rgb(h) for h in TEMAS[tema][1:]]
    r = dict(zip(("FONDO", "LINEA", "TEXTO", "ACENTO", "AMBAR", "ROJO"), v))
    f, l = r["FONDO"], r["LINEA"]
    claro = luz(f) > .18
    if formato == "cristal":
        r["BASE"] = mezcla(f, (255, 255, 255), .64) if claro else mezcla(f, l, .10)
    elif formato == "tarjetas":
        r["BASE"] = mezcla(f, (255, 255, 255), .55) if claro else mezcla(f, l, .09)
    elif formato in ("retro", "tablero"):
        r["BASE"] = mezcla(f, (255, 255, 255), .4) if claro else mezcla(f, (0, 0, 0), .35)
    else:
        r["BASE"] = f
    if tema == "propio":
        for k, q in (("LINEA", 4.5), ("ACENTO", 3.6), ("AMBAR", 3.6), ("ROJO", 3.6)):
            r[k] = _legible_sobre(r[k], r["BASE"], q)
        l = r["LINEA"]
    riel_q = .11 if (not claro and formato in ("tablero", "retro", "cabina")) else .2
    r.update(REJA=mezcla(f, l, .05), REJA2=mezcla(f, l, .12), EJE=mezcla(f, l, .38), RIEL=mezcla(r["BASE"], l, riel_q),
             SEGUNDO=mezcla(f, l, .75) if tema == "negro" else r["AMBAR"], BOTON=mezcla(r["BASE"], l, .12), PIEZA=(mezcla(f, l, .95), mezcla(f, l, .3)) if claro else (mezcla(f, l, .36), r["TEXTO"]))
    r.update(PIE_TEXTO=r["TEXTO"], PIE_LINEA=l, TONOS=[r["BASE"]] * 5)
    if formato == "laboratorio":  # caja oscura con carteles claros
        r["FONDO"] = f = mezcla(l, (0, 0, 0), .35) if claro else f
        hoja = _rgb(TEMAS["papel"][1]) if claro else mezcla(r["TEXTO"], (0, 0, 0), .03)
        tinta = mezcla(f, (0, 0, 0), .55)
        r.update(BASE=hoja, TEXTO=tinta, LINEA=_legible_sobre(mezcla(hoja, tinta, .66), hoja, 5), PIE_TEXTO=hoja, PIE_LINEA=mezcla(hoja, f, .2))
        r["ACENTO"] = tinta if tema == "negro" else _legible_sobre(_vivo(r["ACENTO"]), hoja, 4.2)
        r.update(AMBAR=_legible_sobre(_vivo(r["AMBAR"]), hoja, 4), ROJO=_legible_sobre(_vivo(r["ROJO"]), hoja, 4.2), SEGUNDO=_legible_sobre(_vivo(r["SEGUNDO"]), hoja, 3.5),
                 EJE=mezcla(hoja, tinta, .35), RIEL=mezcla(hoja, tinta, .16), BOTON=mezcla(hoja, tinta, .1), PIEZA=(mezcla(hoja, tinta, .85), mezcla(hoja, tinta, .22)))
    elif formato == "bloques":
        if claro:
            f = mezcla(l, (0, 0, 0), .5)
        blanco = mezcla(f, (255, 255, 255), .97)
        l = mezcla(f, blanco, .93)
        if tema in BLOQUES:
            tonos = [_rgb(h) for h in BLOQUES[tema]]
        else:
            h, sat, _ = colorsys.rgb_to_hsv(*(v / 255 for v in r["ACENTO"]))
            tonos = [tuple(round(v * 255) for v in colorsys.hsv_to_rgb((h + d) % 1, min(.85, sat * 1.2), b))
                     for d, b in ((0, .62), (.07, .5), (.42, .5), (.62, .56), (.7, .42))]
            if sat < .1:
                tonos = [mezcla(f, blanco, b) for b in (.3, .19, .25, .15, .22)]
        for i, t in enumerate(tonos):
            while contraste(t, l) < (2.7 if tema in BLOQUES else 4.2):
                t = mezcla(t, (0, 0, 0), .06)
            tonos[i] = t
        r.update(FONDO=f, BASE=f, TEXTO=blanco, LINEA=l, ACENTO=blanco, AMBAR=(255, 241, 175), ROJO=(255, 228, 95), EJE=mezcla(f, blanco, .55), BOTON=mezcla(f, blanco, .2),
                 SEGUNDO=mezcla(f, blanco, .7) if tema == "negro" else (255, 226, 120), PIE_TEXTO=blanco, PIE_LINEA=l, TONOS=tonos, PIEZA=(mezcla(f, blanco, .3), blanco))
    return r


def aplicar(tema="plano", formato="plano", propio=None):
    C.__dict__.update(colores(tema, formato, propio), formato=formato, version=getattr(C, "version", 0) + 1)
    for f in (letra, mono, _existe, _hoja, icono):
        f.cache_clear()


@lru_cache(None)
def letra(tam, peso=500, ancho=80):
    if C.formato in ("consola", "retro"):
        f = ImageFont.truetype(MONO_ANGOSTA, round(tam * .86 * S))
        f.set_variation_by_axes([min(700, peso)])
    elif C.formato in ("tarjetas", "tablero"):
        f = ImageFont.truetype(ANGOSTA % ("Bold" if peso >= 600 else "Regular"), round(tam * .97 * S))
    else:
        f = ImageFont.truetype(UBUNTU, tam * S)
        w = 90 if C.formato == "diario" else 76 if C.formato == "cabina" else ancho
        f.set_variation_by_axes([w, 300 + (peso - 500) * .5 if C.formato == "minimo" else peso])
    return f


@lru_cache(None)
def mono(tam):
    f = ImageFont.truetype(MONO, tam * S)
    f.set_variation_by_axes([500])
    return f


def titulo(tam):
    return letra(tam, 700, 78)


def entra(texto, tam, lugar, hacer=None):
    """La letra más grande, hasta ese tamaño, con la que el texto entra."""
    hacer = hacer or titulo
    while tam > 9 and ancho(texto, hacer(tam)) > lugar:
        tam -= 1
    return hacer(tam)


def ancho(texto, f):
    return f.getlength(texto) / S


def recortar(texto, f, lugar):
    if ancho(texto, f) <= lugar:
        return texto
    while texto and ancho(texto + "…", f) > lugar:
        texto = texto[:-1]
    return texto.rstrip() + "…"


@lru_cache(4096)
def _existe(c):
    """¿La letra tiene ese signo? Si no, dibujaría un cuadradito."""
    f = letra(14)
    return c == " " or bytes(f.getmask(c)) != bytes(f.getmask("\U0010ffff"))


def legible(texto):
    return " ".join("".join(c if _existe(c) else " " for c in texto).split())


def partir(texto, f, lugar):
    """Renglones que entran en ese lugar; corta en espacios o guiones bajos si puede."""
    r = []
    while texto and ancho(texto, f) > lugar:
        n = len(texto)
        while n > 1 and ancho(texto[:n], f) > lugar:
            n -= 1
        k = max(texto.rfind(" ", 0, n), texto.rfind("_", 0, n)) + 1
        n = k if k > n // 2 else n
        r.append(texto[:n].rstrip())
        texto = texto[n:].lstrip()
    return r + [texto]


def alerta(valor, medio, alto, normal=None):
    return (normal or C.ACENTO) if valor is None or valor < medio else C.AMBAR if valor < alto else C.ROJO


@lru_cache(None)
def _hoja():
    im = Image.new("RGB", (W * S, H * S), C.FONDO)
    g = ImageDraw.Draw(im)
    if C.formato == "plano":
        for n in range(0, W + 1, 8):
            c = C.REJA if n % 40 else C.REJA2
            g.line((n * S, 0, n * S, H * S), fill=c, width=2)
            if n <= H:
                g.line((0, n * S, W * S, n * S), fill=c, width=2)
    elif C.formato == "consola":  # renglones de pantalla vieja
        for y in range(0, H, 3):
            g.line((0, y * S, W * S, y * S), fill=C.REJA, width=S)
    elif C.formato == "cabina":  # cruces tácticas sutiles
        for x in range(24, W, 32):
            for y in range(24, H, 32):
                g.line(((x - 2) * S, y * S, (x + 2) * S, y * S), fill=C.REJA2, width=S)
                g.line((x * S, (y - 2) * S, x * S, (y + 2) * S), fill=C.REJA2, width=S)
    elif C.formato == "retro":  # matriz de puntos VFD
        for y in range(2, H, 6):
            g.line((0, y * S, W * S, y * S), fill=C.REJA, width=S)
    elif C.formato == "cristal":  # degradado suave ambiental
        punta = mezcla(C.FONDO, C.ACENTO, .16) if luz(C.FONDO) < .18 else mezcla(C.FONDO, C.ACENTO, .09)
        for y in range(0, H, 2):
            c = mezcla(punta, C.FONDO, y / H)
            g.rectangle((0, y * S, W * S, (y + 2) * S), fill=c)
    elif C.formato == "tablero":  # fondo técnico con trazo horizontal muy tenue
        for y in range(0, H, 4):
            g.line((0, y * S, W * S, y * S), fill=C.REJA, width=S)
    return im


class Plano:
    """Una lámina. Las coordenadas son las de la pantalla (480x272).

    Las páginas piden cosas ("una zona", "una barra") y cada formato las dibuja a su manera.
    """

    def __init__(self, girar=True):
        self.im = _hoja().copy()
        self.g = ImageDraw.Draw(self.im)
        self.f, self.girar, self.opacos = C.formato, girar, []
        if self.f == "plano":
            self.caja(5, 5, 475, 267, None)

    def _k(self, p):
        return [round(v * S) for v in p]

    def _rect(self, p, radio, fondo, borde, grosor):
        g = max(1, round(grosor * S))
        if radio:
            radio = min(radio, (p[2] - p[0]) / 2, (p[3] - p[1]) / 2)
            self.g.rounded_rectangle(self._k(p), max(0, round(radio * S)), fill=fondo, outline=borde, width=g)
        else:
            self.g.rectangle(self._k(p), fill=fondo, outline=borde, width=g)

    def caja(self, x0, y0, x1, y1, fondo="base", borde="linea", grosor=1.0):
        fondo = C.BASE if fondo == "base" else fondo
        borde = C.LINEA if borde == "linea" else borde
        radio = 11 if self.f == "cristal" else 7 if self.f in ("tarjetas", "neon") else 4 if self.f == "tablero" else 0
        self._rect((x0, y0, x1, y1), radio, fondo, borde, grosor)

    def _esquinas(self, x0, y0, x1, y1, largo=9, color=None, grosor=1.6):
        c = color or C.ACENTO
        for px, py, dx, dy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
            self.linea((px, py + dy * largo, px, py, px + dx * largo, py), c, grosor)

    def zonas(self, *zonas, tonos=None):
        """Reparte la página en partes. Cada formato las separa a su modo. tonos: colores para el de bloques."""
        for i, (x0, y0, x1, y1) in enumerate(zonas):
            if self.f == "bloques":
                t = (tonos or range(5) if len(zonas) > 1 else [None])[i]
                self._rect((0 if x0 <= 5 else x0, 0 if y0 <= 5 else y0, 480 if x1 >= 475 else x1, y1), 0, C.BASE if t is None else C.TONOS[t], None, 0)
                continue
            if self.f == "plano":
                self.caja(x0, y0, x1, y1, None)
            elif self.f in ("tarjetas", "laboratorio"):
                self._rect((x0 + 1.5 if x0 > 5 else 4, y0 + 1.5 if y0 > 5 else 4, x1 - 1.5 if x1 < 475 else 476, y1 - 1.5), 9 if self.f == "tarjetas" else 4, C.BASE, None, 0)
            elif self.f == "cristal":
                p = (x0 + 2 if x0 > 5 else 4, y0 + 2 if y0 > 5 else 4, x1 - 2 if x1 < 475 else 476, y1 - 2)
                borde = mezcla(C.BASE, C.TEXTO, .24)
                self._rect(p, 12, C.BASE, borde, 1.0)
            elif self.f == "cabina":
                p = (x0 + 1.5 if x0 > 5 else 5, y0 + 1.5 if y0 > 5 else 5, x1 - 1.5 if x1 < 475 else 475, y1 - 1.5)
                self._rect(p, 0, None, C.EJE, .7)
                self._esquinas(*p, 9, C.ACENTO, 1.5)
            elif self.f == "retro":
                p = (x0 + 1.5 if x0 > 5 else 4, y0 + 1.5 if y0 > 5 else 4, x1 - 1.5 if x1 < 475 else 476, y1 - 1.5)
                self._rect(p, 3, C.BASE, C.EJE, 1.1)
                self._rect((p[0] + 2, p[1] + 2, p[2] - 2, p[3] - 2), 2, None, C.REJA2, .7)
            elif self.f == "diario":
                self.linea((x0, y0, x1, y0), C.TEXTO, 1.5)
                self.linea((x0, y1, x1, y1), C.LINEA, .8)
                if x0 > 5:
                    self.linea((x0, y0 + 4, x0, y1 - 4), C.EJE, .8)
            elif self.f == "tablero":
                p = (x0 + 2 if x0 > 5 else 4, y0 + 2 if y0 > 5 else 4, x1 - 2 if x1 < 475 else 476, y1 - 2)
                self._rect(p, 5, C.BASE, C.EJE, 1.0)
                self.linea((p[0] + 8, p[1] + 1, min(p[0] + 64, p[2] - 8), p[1] + 1), C.ACENTO, 2.2)
            elif self.f == "neon":
                self._rect((x0 + 1 if x0 > 5 else 4, y0 + 1 if y0 > 5 else 4, x1 - 1 if x1 < 475 else 476, y1 - 1), 8, None, C.EJE, 1)
            elif self.f == "consola":
                self._rect((x0, y0, x1, y1), 0, None, C.EJE, .8)
            # minimalista: el aire separa

    def boton(self, x0, y0, x1, y1, color=None, fondo=None, grosor=1.2):
        """Algo que se puede tocar. color: borde; fondo: si está activado."""
        color = color or C.LINEA
        if fondo:
            self.opacos.append((x0, y0, x1, y1))
        if self.f == "bloques" and not fondo:
            self.tono = (getattr(self, "tono", -1) + 1) % 5
            self._rect((x0, y0, x1, y1), 0, C.TONOS[self.tono], color if grosor >= 2 else None, grosor)
        elif self.f == "cabina":
            self._rect((x0, y0, x1, y1), 0, fondo or C.BASE, C.EJE, .8)
            self._esquinas(x0, y0, x1, y1, 7, color, max(1.4, grosor))
        elif self.f == "diario":
            self._rect((x0, y0, x1, y1), 0, fondo or C.BASE, color if fondo is None else color, max(1.6, grosor))
        elif self.f == "cristal":
            borde = color if (grosor >= 2 or fondo) else mezcla(C.BOTON, C.TEXTO, .28)
            self._rect((x0, y0, x1, y1), 11, fondo or C.BOTON, borde, 1.1 if grosor < 2 else grosor)
        elif self.f == "tablero":
            self._rect((x0, y0, x1, y1), 5, fondo or C.BOTON, color if grosor >= 2 else C.EJE, grosor)
            if not fondo:
                self.linea((x0 + 4, y0 + 1.5, min(x0 + 26, x1 - 4), y0 + 1.5), color, 2.0)
        elif self.f == "retro":
            self._rect((x0, y0, x1, y1), 3, fondo or C.BOTON, color, max(1.2, grosor))
        elif self.f in ("tarjetas", "minimo", "laboratorio", "bloques") and grosor < 2:
            self._rect((x0, y0, x1, y1), {"laboratorio": 4, "bloques": 0}.get(self.f, 9), fondo or C.BOTON, None, 0)
        else:
            self._rect((x0, y0, x1, y1), 9 if self.f in ("tarjetas", "minimo", "neon") else 0, fondo or C.BASE, color, grosor)

    def linea(self, p, color=None, grosor=0.9):
        self.g.line(self._k(p), fill=color or C.LINEA, width=max(1, round(grosor * S)), joint="curve")

    def circulo(self, x, y, r, fondo=None, borde="linea", grosor=0.9):
        self.g.ellipse(self._k((x - r, y - r, x + r, y + r)), fill=C.BASE if fondo == "base" else fondo,
                       outline=C.LINEA if borde == "linea" else borde, width=round(grosor * S))

    def arco(self, x, y, r, a, b, color, grosor, redondo=False):
        self.g.arc(self._k((x - r, y - r, x + r, y + r)), a, b, fill=color, width=round(grosor * S))
        if redondo:
            for q in (a, b):
                q = math.radians(q)
                self.circulo(x + (r - grosor / 2) * math.cos(q), y + (r - grosor / 2) * math.sin(q), grosor / 2 - .1, color, None)

    def poligono(self, p, color):
        self.g.polygon(self._k(p), fill=color)

    def texto(self, x, y, t, f, color=None, a="ls"):
        """a: l/m/r y s (línea de base) o m (centro), como en PIL."""
        self.g.text((round(x * S), round(y * S)), t, font=f, fill=color or C.TEXTO, anchor=a)

    def pegar(self, im, x, y):
        """Imagen ya preparada a 4x."""
        self.im.paste(im, (round(x * S), round(y * S)), im)
        self.opacos.append((x, y, x + im.width / S, y + im.height / S))

    def cota(self, x0, y0, x1, y1, color=None, grosor=0.9):
        """Medida: en el plano, una línea con una flecha en cada punta."""
        self.linea((x0, y0, x1, y1), color, grosor)
        if self.f in ("minimo", "tarjetas"):
            return
        a, punta = math.atan2(y1 - y0, x1 - x0), min(7, math.hypot(x1 - x0, y1 - y0) / 2)
        for x, y, s in ((x0, y0, punta), (x1, y1, -punta)):
            self.poligono((x, y, x + s * math.cos(a + .3), y + s * math.sin(a + .3),
                           x + s * math.cos(a - .3), y + s * math.sin(a - .3)), color or C.LINEA)

    def barra(self, x, y, largo, alto, pct, color=None):
        color = color or C.ACENTO
        q = min(100, max(0, pct)) / 100
        fin = x + largo * q
        if self.f == "bloques":
            fondo = mezcla(self.im.getpixel(tuple(self._k((x + 1, y + 1)))), (0, 0, 0), .34)
            self._rect((x, y, x + largo, y + alto), 0, fondo, None, 0)
            if q > 0:
                self._rect((x, y, max(x + 2, fin), y + alto), 0, color, None, 0)
        elif self.f == "laboratorio":  # una regla
            n = max(10, round(largo / 65) * 10)
            for i in range(n + 1):
                k = x + largo * i / n
                self.linea((k, y + alto * .45, k, y + alto * (1 if i % 5 == 0 else .8)), C.LINEA, .8 if i % 5 == 0 else .5)
            self._rect((x, y, x + largo, y + alto * .42), 0, C.RIEL, None, 0)
            if q > 0:
                self._rect((x, y, max(x + 1, fin), y + alto * .42), 0, color, None, 0)
            self.poligono((fin - 4, y - 1.5, fin + 4, y - 1.5, fin, y + alto * .75), C.TEXTO)
        elif self.f == "tarjetas":
            self._rect((x, y, x + largo, y + alto), alto / 2, C.RIEL, None, 0)
            if q > 0:
                self._rect((x, y, max(x + alto, fin), y + alto), alto / 2, color, None, 0)
        elif self.f == "minimo":
            m = y + alto / 2
            self.linea((x, m, x + largo, m), C.RIEL, 1.4)
            if q > 0:
                self.linea((x, m, max(x + 2, fin), m), color, 3.2)
        elif self.f == "consola":
            n = max(1, round(largo / 6))
            paso = largo / n
            for i in range(n):
                lleno = i < round(n * q) or (i == 0 and q > 0)
                self._rect((x + i * paso, y, x + (i + 1) * paso - 1.8, y + alto), 0, color if lleno else C.RIEL, None, 0)
        elif self.f == "neon":
            self._rect((x, y, x + largo, y + alto), alto / 2, None, C.EJE, .9)
            if q > 0:
                self._rect((x + 1.8, y + 1.8, max(x + alto, fin) - 1.8, y + alto - 1.8), alto / 2, color, None, 0)
        elif self.f == "cabina":  # barra táctica con marcas y cursor
            self._rect((x, y + 1, x + largo, y + alto - 1), 0, C.RIEL, C.EJE, .7)
            if q > 0:
                self._rect((x + 1, y + 2, max(x + 3, fin), y + alto - 2), 0, color, None, 0)
                self.linea((fin, y - 2, fin, y + alto + 2), C.TEXTO, 1.4)
            for i in range(1, 5):
                tx = x + largo * i / 5
                self.linea((tx, y, tx, y + alto), C.BASE, .8)
        elif self.f == "retro":  # vúmetro LED por segmentos (acento -> ámbar -> rojo)
            n = max(8, round(largo / 7))
            paso = largo / n
            act = round(n * q)
            for i in range(n):
                lleno = i < act or (i == 0 and q > 0)
                frac = (i + 1) / n
                seg_c = C.ROJO if frac > .86 else C.AMBAR if frac > .7 else color
                self._rect((x + i * paso, y, x + (i + 1) * paso - 2.0, y + alto), 1.2, seg_c if lleno else C.RIEL, None, 0)
        elif self.f == "diario":  # barra editorial sólida con filete
            self._rect((x, y, x + largo, y + alto), 0, C.RIEL, C.TEXTO, 1.0)
            if q > 0:
                self._rect((x, y, max(x + 2, fin), y + alto), 0, color, None, 0)
        elif self.f == "cristal":  # píldora suave con punto brillante en la punta
            self._rect((x, y, x + largo, y + alto), alto / 2, C.RIEL, mezcla(C.BASE, C.TEXTO, .2), .7)
            if q > 0:
                r_f = max(x + alto, fin)
                self._rect((x, y, r_f, y + alto), alto / 2, color, None, 0)
                self.circulo(r_f - alto / 2, y + alto / 2, max(1.5, alto * .26), C.TEXTO, None)
        elif self.f == "tablero":  # segmentos inclinados tipo tacómetro deportivo
            n = max(8, round(largo / 8.5))
            paso = largo / n
            sesgo = alto * .45
            act = round(n * q)
            for i in range(n):
                lleno = i < act or (i == 0 and q > 0)
                frac = (i + 1) / n
                seg_c = C.ROJO if frac > .84 else C.AMBAR if frac > .72 else color
                sx0 = x + i * paso
                sx1 = sx0 + paso - 2.4
                self.poligono((sx0 + sesgo, y, sx1 + sesgo, y, sx1, y + alto, sx0, y + alto), seg_c if lleno else C.RIEL)
        else:  # rayada, como el corte de una pieza
            self.caja(x, y, x + largo, y + alto)
            k = x + 2.5
            while k < fin + alto:
                a, b = max(x, k - alto), min(k, fin)
                if b > a:
                    self.linea((a, y + alto - (a - k + alto), b, y + alto - (b - k + alto)), color, 1)
                k += 5
            self.linea((fin, y - 2, fin, y + alto + 2), C.TEXTO, 1.3)

    def dial(self, cx, cy, nombre, pct, dato="", color=None, color_dato=None):
        """Indicador redondo de la página de la computadora (radio 50)."""
        r, q = 50, min(100, max(0, pct or 0)) / 100
        color, color_dato = color or C.ACENTO, color_dato or C.TEXTO
        n = "--" if pct is None else f"{pct:.0f}"
        chica = letra(14, 600)
        if self.f == "bloques":
            i = round((cx - 86) / 146)
            x0, x1 = (0, 159, 305)[i], (159, 305, 480)[i]
            t = C.TONOS[i]
            self._rect((x0, 0, x1, 152), 0, mezcla(t, (0, 0, 0), .3), None, 0)
            self._rect((x0, 152 - 152 * q, x1, 152), 0, t, None, 0)
            if color != C.ACENTO:  # aviso: una franja arriba del nivel
                self._rect((x0, 149 - 149 * q, x1, 154 - 149 * q), 0, color, None, 0)
            fin = min(x1 - 10, 430)
            self.texto(x0 + 12, 28, nombre, titulo(17))
            self.texto(fin, 28, dato, entra(dato, 14, fin - x0 - 20 - ancho(nombre, titulo(17)), letra), color_dato, "rs")
            self.texto(x0 + 10, 138, n, titulo(92 if len(n) < 3 else 76))
            return
        if self.f == "laboratorio":
            self.giro = C.PIE_LINEA
            cy, r = 79, 70
            self.circulo(cx, cy, r, C.BASE, C.EJE, 2)
            self.arco(cx, cy, r - 6, 354, 390, C.ROJO, 2.5)
            for i in range(51):
                a = math.radians(150 + 4.8 * i)
                largo = 9 if i % 10 == 0 else 6 if i % 5 == 0 else 4
                self.linea((cx + (r - 6) * math.cos(a), cy + (r - 6) * math.sin(a), cx + (r - 6 - largo) * math.cos(a), cy + (r - 6 - largo) * math.sin(a)),
                           C.TEXTO, 1.1 if i % 10 == 0 else .7)
                if i % 10 == 0:
                    self.texto(cx + (r - 23) * math.cos(a), cy + (r - 23) * math.sin(a), str(i * 2), letra(11), C.LINEA, "mm")
            a = math.radians(150 + 240 * q)
            co, si = math.cos(a), math.sin(a)
            if pct is not None:
                self.poligono((cx + (r - 12) * co, cy + (r - 12) * si, cx - 14 * co - 3.5 * si, cy - 14 * si + 3.5 * co, cx - 14 * co + 3.5 * si, cy - 14 * si - 3.5 * co),
                              C.TEXTO if color == C.TEXTO else color)
            self.circulo(cx, cy, 6, C.TEXTO, None)
            self.circulo(cx, cy, 2, C.BASE, None)
            self.texto(cx, cy + 39, n + ("%" if pct is not None and dato != "°C" else ""), titulo(23), None, "ms")
            t = f"{nombre} {dato}".strip()
            self.texto(cx, cy + 54, t, entra(t, 13, 78, letra), color_dato if color_dato in (C.AMBAR, C.ROJO) else C.LINEA, "ms")
            return
        if self.f == "minimo":
            self.texto(cx - r - 8, cy - r - 4, nombre, letra(17), C.LINEA)
            self.texto(cx - r - 8, cy + 28, n, titulo(72 if len(n) < 3 else 58))
            self.barra(cx - r - 8, cy + 38, 112, 6, pct or 0, color)
            self.texto(cx - r - 8, cy + 62, dato, chica, color_dato)
            return
        if self.f == "diario":  # bloque tipográfico suizo
            x0 = cx - r - 12
            w_b = 122
            self.linea((x0, 14, x0 + w_b, 14), color, 3.2)
            self.texto(x0, 34, nombre.upper(), titulo(14), C.LINEA)
            self.texto(x0, 99, n + ("%" if pct is not None and dato != "°C" else ""), titulo(54 if len(n) < 3 else 44))
            self.barra(x0, 112, w_b, 8, pct or 0, color)
            self.linea((x0, 126, x0 + w_b, 126), C.EJE, .7)
            self.texto(x0 + w_b, 143, dato, chica, color_dato, "rs")
            return
        if self.f == "tablero":  # tacómetro deportivo con zona roja y aguja en el aro
            cy += 4
            r = 52
            self.texto(cx - r - 12, 26, nombre, titulo(16), C.LINEA)
            self.circulo(cx, cy, r, C.BASE, C.EJE, 1.4)
            # ticks radiales + zona roja 80..100%
            for i in range(25):
                a = math.radians(135 + 270 * i / 24)
                rojo = i >= 19
                largo_t = 7 if i % 4 == 0 else 4
                self.linea((cx + (r - 3) * math.cos(a), cy + (r - 3) * math.sin(a),
                            cx + (r - 3 - largo_t) * math.cos(a), cy + (r - 3 - largo_t) * math.sin(a)),
                           C.ROJO if rojo else C.LINEA, 1.3 if i % 4 == 0 else .8)
            self.arco(cx, cy, r - 1.5, 351, 405, C.ROJO, 2.8)
            self.arco(cx, cy, r - 11, 135, 405, C.RIEL, 7)
            if q:
                self.arco(cx, cy, r - 11, 135, 135 + max(2, 270 * q), color, 7)
                ang = math.radians(135 + 270 * q)
                self.linea((cx + (r - 22) * math.cos(ang), cy + (r - 22) * math.sin(ang),
                            cx + (r - 2) * math.cos(ang), cy + (r - 2) * math.sin(ang)), C.TEXTO, 2.4)
            self.texto(cx, cy + 2, n, titulo(38 if len(n) < 3 else 32), C.TEXTO, "mm")
            self.texto(cx, cy + r - 8, dato, chica, color_dato, "ms")
            return
        if self.f == "cabina":  # dial HUD táctico con marcas cardinales
            cy += 4
            self.texto(cx - r - 12, 27, nombre, titulo(16), C.ACENTO)
            self.circulo(cx, cy, r + 2, None, C.EJE, .8)
            for i in range(12):
                if i == 3:
                    continue  # deja libre el dato inferior
                a = math.radians(i * 30)
                self.linea((cx + (r + 2) * math.cos(a), cy + (r + 2) * math.sin(a),
                            cx + (r - 4) * math.cos(a), cy + (r - 4) * math.sin(a)), C.LINEA if i % 3 == 0 else C.EJE, 1.1 if i % 3 == 0 else .7)
            self.arco(cx, cy, r - 7, 135, 405, C.RIEL, 6)
            if q:
                self.arco(cx, cy, r - 7, 135, 135 + max(2, 270 * q), color, 6)
            self._esquinas(cx - 24, cy - 19, cx + 24, cy + 19, 5, C.EJE, 1.0)
            self.texto(cx, cy + 1, n, titulo(34), C.TEXTO, "mm")
            self.texto(cx, cy + r - 3, dato, chica, color_dato, "ms")
            return
        if self.f == "retro":  # aro de 24 LEDs con color progresivo
            cy += 4
            self.texto(cx - r - 12, 27, nombre, titulo(16), C.LINEA)
            act = round(24 * q)
            for i in range(24):
                a = 135 + i * 11.25
                lleno = i < act or (i == 0 and q > 0)
                led_c = C.ROJO if i >= 20 else C.AMBAR if i >= 16 else color
                self.arco(cx, cy, r, a + 1.5, a + 8.5, led_c if lleno else C.RIEL, 8.5)
            self.texto(cx, cy + 1, n, titulo(34), C.TEXTO, "mm")
            self.texto(cx, cy + r - 3, dato, chica, color_dato, "ms")
            return
        if self.f == "cristal":  # halo suave + píldora inferior
            cy += 2
            self.texto(cx - r - 12, 27, nombre, titulo(16), C.LINEA)
            self.circulo(cx, cy, r - 1, mezcla(C.BASE, C.FONDO, .25), mezcla(C.BASE, C.TEXTO, .18), 1.0)
            self.arco(cx, cy, r - 4, 135, 405, C.RIEL, 8, True)
            if q:
                self.arco(cx, cy, r - 4, 135, 135 + max(2, 270 * q), color, 8, True)
            self.texto(cx, cy - 2, n, titulo(35), C.TEXTO, "mm")
            if dato:
                w_p = max(46, ancho(dato, chica) + 16)
                self._rect((cx - w_p / 2, cy + r - 16, cx + w_p / 2, cy + r + 3), 9, C.BOTON, mezcla(C.BASE, C.TEXTO, .22), .8)
                self.texto(cx, cy + r - 6, dato, chica, color_dato, "mm")
            return
        self.texto(cx - r - 14, 28, nombre, titulo(17))
        if self.f == "plano":
            self.linea((cx - r - 10, cy, cx + r + 10, cy), C.EJE, .7)
            self.linea((cx, cy - r - 10, cx, cy + r + 10), C.EJE, .7)
            self.circulo(cx, cy, r)
            if q:
                self.arco(cx, cy, r - 2.5, -90, -90 + 360 * q, color, 8)
            self.circulo(cx, cy, r - 12.5, "base")
            if dato:
                x, y = cx + r * .67, cy + r * .74
                f_d = entra(dato, 14, max(36, 469 - (x + 12)), lambda tam: letra(tam, 600))
                fin_d = min(471, x + 14 + ancho(dato, f_d))
                self.linea((x, y, x + 10, y + 13, fin_d, y + 13))
                self.texto(x + 12, y + 10, dato, f_d, color_dato)
        else:
            cy += 4
            if self.f == "consola":
                for i in range(27):
                    a = 135 + i * 10
                    self.arco(cx, cy, r, a + 1.5, a + 8.5, color if i < round(27 * q) or (i == 0 and q) else C.RIEL, 9)
            else:
                g = 9 if self.f == "tarjetas" else 5
                self.arco(cx, cy, r, 135, 405, C.RIEL, g, True)
                if q:
                    self.arco(cx, cy, r, 135, 135 + max(2, 270 * q), color, g, True)
            self.texto(cx, cy + r - 3, dato, chica, color_dato, "ms")
        self.texto(cx, cy + 1, n, titulo(36), None, "mm")

    def curva(self, x, y, largo, alto, valores, tope, color, grosor=1.5):
        n = len(valores) - 1
        if self.f == "retro" and grosor > 1.4:  # histograma digital escalonado
            paso = largo / max(1, len(valores) // 2)
            for i in range(0, len(valores), 2):
                h_b = alto * min(1, valores[i] / tope)
                if h_b > 1:
                    bx = x + (i // 2) * paso
                    self._rect((bx, y + alto - h_b, bx + paso - 1.5, y + alto), 0, color, None, 0)
            return
        if self.f in ("cabina", "tablero") and grosor > 1.4:
            for k in (.25, .5, .75):
                self.linea((x, y + alto * k, x + largo, y + alto * k), C.EJE, .5)
        p = [q for i, v in enumerate(valores) for q in (x + largo * i / n, y + alto * (1 - min(1, v / tope)))]
        if self.f in ("tarjetas", "cristal") and grosor > 1.4:  # relleno suave debajo
            self.poligono(p + [x + largo, y + alto, x, y + alto], mezcla(C.BASE, color, .28 if self.f == "cristal" else .25))
        self.linea(p, color, grosor)

    def rotulo(self, celdas, x=5):
        """Datos al pie: [(ancho, texto, letra, color)]; el último llega hasta el borde."""
        if self.f in ("plano", "consola", "retro", "cabina"):
            borde = C.LINEA if self.f == "plano" else C.EJE
            self._rect((5, PIE, 475, 267), 3 if self.f == "retro" else 0, C.BASE, borde, 1 if self.f == "plano" else .8)
            if self.f == "cabina":
                self._esquinas(5, PIE, 475, 267, 6, C.ACENTO, 1.3)
        elif self.f == "diario":
            self.linea((5, PIE, 475, PIE), C.TEXTO, 1.8)
            self.linea((5, PIE + 3, 475, PIE + 3), C.LINEA, .7)
        elif self.f == "tablero":
            self._rect((4, PIE + 1, 476, 268), 4, C.BASE, C.EJE, .9)
            self.linea((12, PIE + 1.5, 92, PIE + 1.5), C.ACENTO, 2.0)
        for i, (largo, t, f, color) in enumerate(celdas):
            fin = 475 if i == len(celdas) - 1 else x + largo
            if self.f == "laboratorio":  # sobre la caja oscura
                color = {C.TEXTO: C.PIE_TEXTO, C.LINEA: C.PIE_LINEA}.get(color) or _legible_sobre(color or C.PIE_TEXTO, C.FONDO, 4.5)
                if i:
                    self.linea((x, PIE + 8, x, 262), mezcla(C.FONDO, C.PIE_TEXTO, .3))
            if self.f in ("tarjetas", "cristal"):
                borde = mezcla(C.BASE, C.TEXTO, .22) if self.f == "cristal" else None
                self._rect((x + 1.5 if i else 4, PIE + 1.5, fin - 1.5 if fin < 475 else 476, 268), 10 if self.f == "cristal" else 8, C.BASE, borde, .9 if borde else 0)
            elif i and self.f in ("plano", "consola", "retro", "cabina", "diario", "tablero"):
                self.linea((x, PIE + (4 if self.f == "diario" else 0), x, 267), C.LINEA if self.f == "plano" else C.EJE)
            self.texto((x + fin) / 2, 253, recortar(t, f, fin - x - 10), f, color, "mm")
            x = fin

    def lista(self):
        if self.girar:
            if self.f == "plano":
                self.g.rectangle(self._k((436, 8, 472, 31)), fill=C.BASE)
            giro = getattr(self, "giro", C.LINEA)
            self.arco(455, 22, 8, -50, 220, giro, 1.4)
            a = math.radians(-50)
            x, y = 455 + 8 * math.cos(a), 22 + 8 * math.sin(a)
            self.poligono((x - 6, y - 2, x + 2.5, y - 5, x + 2, y + 4), giro)
        im = self.im.reduce(S)
        if self.f in ("neon", "retro") and luz(C.FONDO) < .18:  # resplandor alrededor de lo que brilla, sin lavar íconos ni botones llenos
            brillo = ImageChops.subtract(im, Image.new("RGB", im.size, C.FONDO))
            zonas = [tuple(round(v) for v in z) for z in self.opacos]
            for z in zonas:
                brillo.paste((0, 0, 0), z)
            if self.f == "neon":
                brillo = brillo.filter(ImageFilter.GaussianBlur(5)).point(lambda v: v * 4 // 5)
            else:
                brillo = brillo.filter(ImageFilter.GaussianBlur(2.5)).point(lambda v: v // 3)
            for z in zonas:
                brillo.paste((0, 0, 0), z)
            im = ImageChops.add(im, brillo)
        return im


def modelo(im, ancho_, alto):
    """La imagen de la pieza en tonos del plano, a 4x y sin márgenes."""
    a = im.getchannel("A")
    b = a.getbbox()
    if not b:
        return None
    im, a = im.crop(b), a.crop(b)
    q = min(ancho_ * S / im.width, alto * S / im.height)
    gris = Image.new("L", im.size, 128)
    gris.paste(im.convert("L"), (0, 0), a)
    r = ImageOps.colorize(ImageOps.autocontrast(gris, cutoff=1, mask=a.point(lambda v: 255 if v > 200 else 0)), *C.PIEZA).convert("RGBA")
    r.putalpha(a)
    return r.resize((max(1, round(im.width * q)), max(1, round(im.height * q))), Image.LANCZOS)


# --- clima, en líneas ---
@lru_cache(None)
def icono(tipo, dia):
    """Ícono de 60x56 a 4x, con fondo transparente."""
    im = Image.new("RGBA", (60 * S, 56 * S), C.BASE + (0,))
    g = ImageDraw.Draw(im)
    n = round(1.7 * S)

    def k(*p):
        return [v * S for v in p]

    def astro(x, y, r):
        if dia:
            g.ellipse(k(x - r, y - r, x + r, y + r), fill=C.BASE, outline=C.SEGUNDO, width=n)
            for i in range(8):
                c, s = math.cos(i * math.pi / 4), math.sin(i * math.pi / 4)
                g.line(k(x + c * (r + 4), y + s * (r + 4), x + c * (r + 9), y + s * (r + 9)), fill=C.SEGUNDO, width=n)
        else:
            m = Image.new("L", im.size)
            d = ImageDraw.Draw(m)
            for borde, v in ((0, 255), (1.7, 0)):
                t = Image.new("L", im.size)
                e = ImageDraw.Draw(t)
                q = r + 3 - borde
                e.ellipse(k(x - q, y - q, x + q, y + q), fill=255)
                z = r + 1 + borde
                e.ellipse(k(x + 7 - z, y - 6 - z, x + 7 + z, y - 6 + z), fill=0)
                m.paste(v, (0, 0), t)
            im.paste(C.TEXTO + (255,), (0, 0), m)

    def nube(y):
        for color, m in ((C.TEXTO, 0), (C.BASE, 1.7)):
            for x0, y0, x1, y1 in ((4, 14, 26, 36), (15, 2, 42, 29), (32, 11, 57, 36)):
                g.ellipse(k(x0 + m, y + y0 + m, x1 - m, y + y1 - m), fill=color)
            g.rectangle(k(15, y + 18 + m, 45, y + 36 - m), fill=color)

    if tipo == "sol":
        astro(30, 28, 13)
    elif tipo == "parcial":
        astro(41, 18, 9)
        nube(17)
    elif tipo == "niebla":
        for i, (a, b) in enumerate(((12, 46), (5, 55), (12, 46), (19, 40))):
            g.line(k(a, 12 + i * 10, b, 12 + i * 10), fill=C.TEXTO, width=n)
    else:
        nube(10 if tipo == "nube" else 1)
        if tipo == "rayo":
            g.polygon(k(32, 30, 21, 44, 29, 44, 25, 55, 39, 40, 31, 40, 36, 30), fill=C.SEGUNDO)
        elif tipo == "lluvia":
            for x in (17, 30, 43):
                g.line(k(x, 41, x - 5, 52), fill=C.ACENTO, width=round(2 * S))
        elif tipo == "nieve":
            for x, y in ((16, 45), (30, 51), (44, 45)):
                g.ellipse(k(x - 2.5, y - 2.5, x + 2.5, y + 2.5), fill=C.TEXTO)
    return im


# --- reloj: la misma lámina en la PC y en el Pad ---
def letras_reloj():
    return dict(hora=entra("00:00", 112, 262), fecha=entra(fecha_larga(DIAS.index("miércoles"), 30, MESES.index("setiembre") + 1), 21, 268), temp=entra("-10°", 46, 88),
                medio=titulo(16), chico=letra(14))


def fondo_reloj(p):
    p.zonas((5, 5, 286, 170), (286, 5, 475, 170), (5, 170, 475, PIE), tonos=(0, None, 3))
    for h in range(25):  # el día, como una regla de 24 horas
        x = 18 + h * 18.5
        p.linea((x, 206, x, 206 - (9 if h % 6 == 0 else 5)), C.LINEA, 1 if h % 6 == 0 else .7)
        if h % 6 == 0:
            p.texto(x, 229, str(h), letra(13), C.LINEA, "ms")
    p.linea((18, 206, 462, 206))


def identidad(cfg):
    """Cambia si hay que volver a mandarle los dibujos al Pad."""
    v = [VERSION, textos(cfg["idioma"]), cfg["tema"], cfg["formato"], cfg["brillo"], cfg.get("pad"), colores(cfg["tema"], cfg["formato"], cfg["propio"])]
    return hashlib.sha256(json.dumps(v, sort_keys=True).encode()).hexdigest()[:16]


_GAMMA_PAD = [min(255, round(255 * ((i / 255.0) ** 1.45))) for i in range(256)] * 3


def calibrar_pad(im):
    """Compensa el bajo contraste y gama lavada del LCD TN del Nebula Pad."""
    im = im.convert("RGB").point(_GAMMA_PAD)
    im = ImageEnhance.Contrast(im).enhance(1.15)
    return ImageEnhance.Color(im).enhance(1.75)


def generar(destino, cfg):
    """Todo lo que el Pad necesita para dibujar su reloj sin fuentes ni suavizado propios."""
    from nebula_clima import CODIGOS
    p = Plano()
    fondo_reloj(p)
    p.rotulo([(115, "", letra(14), None), (210, "", letra(14), None), (0, "", letra(14), None)])
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        def png(nombre, im):
            b = io.BytesIO()
            im.save(b, "PNG")
            z.writestr(nombre + ".png", b.getvalue())
        png("fondo", calibrar_pad(p.lista()))
        for tipo in sorted({t for _, t in CODIGOS.values()}):
            for dia in (True, False):
                png(f"{tipo}_{int(dia)}", icono(tipo, dia).reduce(S))
        pad = cfg.get("pad") or {}
        indice = dict(id=identidad(cfg), textos=textos(cfg["idioma"]), brillo=cfg["brillo"],
                      pad=dict(ciudad=pad.get("ciudad", ""), lat=pad.get("lat"), lon=pad.get("lon"), mac=pad.get("mac", "")),
                      colores={k: getattr(C, k) for k in ("BASE", "TEXTO", "LINEA", "ACENTO", "AMBAR", "PIE_TEXTO", "PIE_LINEA")}, tam={})
        normales = "".join(map(chr, range(32, 127))) + "áéíóúñüÁÉÍÓÚÑ°·…"
        for nombre, f in letras_reloj().items():
            tam = math.ceil(f.size / S)
            signos = "0123456789:-" if nombre == "hora" else normales
            alto = math.ceil(tam * 1.4)
            indice["tam"][nombre] = tam
            tira, x, indice[nombre] = Image.new("L", (len(signos) * (tam + 6), alto)), 0, {}
            for c in signos:
                w = math.ceil(ancho(c, f)) + 4
                q = Image.new("L", (w * S, alto * S))
                ImageDraw.Draw(q).text((2 * S, tam * S), c, font=f, fill=255, anchor="ls")
                tira.paste(q.reduce(S), (x, 0))
                indice[nombre][c] = (x, w, round(ancho(c, f), 3))
                x += w
            png("letra_" + nombre, tira.crop((0, 0, x, alto)))
        z.writestr("indice.json", json.dumps(indice))


aplicar()

if __name__ == "__main__":
    import nebula_config
    from nebula_plano import generar as g  # la misma copia del módulo que usa la configuración
    # nebula_plano.py [destino.zip] [configuración en JSON]
    cfg = nebula_config.revisar(json.loads(sys.argv[2])) if len(sys.argv) > 2 else nebula_config.leer()
    nebula_config.usar(cfg)
    g(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).with_name("nebula_dibujos.zip"), cfg)
