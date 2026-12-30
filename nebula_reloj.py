"""Corre en el Nebula Pad sin depender de la PC: muestra un reloj propio y,
cuando la PC se conecta, los cuadros que ella manda.

Botón de arriba a la derecha, mantenido casi un segundo: gira la imagen 180°. Otro toque: avisa a la PC dónde fue ("T x y"). Dedo apoyado 3 s: sale y vuelve la interfaz de Creality.
Con --fijo (instalado en el arranque) corre en primer plano y ese gesto lo reinicia.
Escucha solo en 127.0.0.1; la PC entra por el túnel SSH. No cambia el arranque.
"""
import fcntl, io, json, math, mmap, os, select, signal, socket, struct, subprocess, sys, time, zipfile, zlib
from PIL import Image, ImageDraw
from nebula_clima import CIUDAD, CODIGOS, LAT, LON, Clima

PUERTO, ESPERA, SALIDA = 7777, 15, 3
W, H = 480, 272
CUADRO = W * H * 4
EVENTO = struct.Struct("llHHi")
EVIOCGRAB = 0x80044590  # valor para MIPS
FIJO = "--fijo" in sys.argv
BASE = "/usr/data/nebula" if FIJO else "/tmp"
PIDFILE = "/tmp/nebula_fijo.pid" if FIJO else "/tmp/nebula_reloj.pid"
GIRAR = BASE + "/nebula_girar"  # si existe, la imagen va dada vuelta 180°
ZONA_GIRAR = (415, 52)  # el botón responde con x mayor e y menor que esto
REBOTE = 0.1  # segundos: si el dedo vuelve antes, es el mismo toque
MANTENER = 0.7  # segundos apretado para girar; un toque corto ahí es un toque común
PAUSAR = ("Monitor", "display-server", "wifi-server")
DIAS = "lunes martes miércoles jueves viernes sábado domingo".split()
MESES = ("enero febrero marzo abril mayo junio julio agosto setiembre "
         "octubre noviembre diciembre").split()

# Brillo, en %: de día, desde que se pone el sol y de madrugada. Un toque lo sube por un rato.
# Se cambia desde la app de la PC, que lo manda junto con los dibujos.
BRILLO = dict(dia=100, noche=50, madrugada=25, tocar=70, duerme=23, despierta=7)
SUBIDO = 20  # segundos


def salir(*_):
    raise SystemExit(0)


def pids(nombre):
    try:
        return [int(p) for p in subprocess.check_output(["pidof", nombre]).split()]
    except subprocess.CalledProcessError:
        return []


def mi_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))  # UDP: no envía nada, solo elige la interfaz
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def hay_sol(t):
    """¿El sol está sobre el horizonte acá? Cálculo aproximado, sin internet."""
    g = time.gmtime(t)
    a = 2 * math.pi * (g.tm_yday - 81) / 365
    decl = math.radians(23.44) * math.sin(a)
    corr = 9.87 * math.sin(2 * a) - 7.53 * math.cos(a) - 1.5 * math.sin(a)  # minutos
    angulo = math.radians(15 * (g.tm_hour + g.tm_min / 60.0 + corr / 60 + LON / 15.0 - 12))
    lat = math.radians(LAT)
    return math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(angulo) > math.sin(math.radians(-0.83))


def de_madrugada(h, duerme, despierta):
    return duerme <= h or h < despierta if duerme > despierta else duerme <= h < despierta


def brillo_ideal(t, tocado):
    """% que corresponde ahora; None mientras no se sepa la hora."""
    h = time.localtime(t)
    if h.tm_year <= 2024:
        return None
    if de_madrugada(h.tm_hour, BRILLO["duerme"], BRILLO["despierta"]):
        base = BRILLO["madrugada"]
    else:
        base = BRILLO["dia"] if hay_sol(t) else BRILLO["noche"]
    return max(base, BRILLO["tocar"]) if tocado else base


class Brillo:
    def __init__(self, base="/sys/class/backlight"):
        self.luces = []
        for n in os.listdir(base) if os.path.isdir(base) else []:
            try:
                with open("%s/%s/max_brightness" % (base, n)) as f:
                    self.luces.append(("%s/%s/brightness" % (base, n), int(f.read())))
            except (OSError, ValueError):
                pass
        self.ahora, self.hasta, self.revisado = None, 0, 0

    def poner(self, pct):
        for ruta, tope in self.luces:
            try:
                with open(ruta, "w") as f:
                    f.write(str(max(1, tope * pct // 100)))
            except OSError:
                pass
        self.ahora = pct

    def tocar(self):
        self.hasta = time.monotonic() + SUBIDO
        ideal = brillo_ideal(time.time(), True)
        if ideal and (self.ahora is None or self.ahora < ideal):
            self.poner(ideal)

    def seguir(self):
        """Se llama seguido: acerca el brillo de a poco, para que no salte."""
        m = time.monotonic()
        if m - self.revisado < 0.4:
            return
        self.revisado = m
        ideal = brillo_ideal(time.time(), m < self.hasta)
        if ideal and ideal != self.ahora:
            if self.ahora is None:
                self.poner(ideal)
            else:
                self.poner(max(ideal, self.ahora - 4) if ideal < self.ahora else min(ideal, self.ahora + 4))


class Dibujos:
    """Fondo, íconos y letras ya dibujados en la PC (nebula_plano.py)."""

    def __init__(self, ruta):
        self.ruta, self.marca, self.visto = ruta, os.stat(ruta).st_mtime, 0
        with zipfile.ZipFile(ruta) as z:
            self.im = {n[:-4]: Image.open(io.BytesIO(z.read(n))) for n in z.namelist() if n.endswith(".png")}
            self.letras = json.loads(z.read("indice.json").decode())
        for im in self.im.values():
            im.load()
        self.tam = self.letras["tam"]
        self.textos = self.letras.get("textos", {})  # traducciones; en español no hacen falta
        self.color = {k: tuple(v) for k, v in self.letras["colores"].items()}
        reloj(*PRUEBA, dibujos=self)  # si algo falta, falla acá y sigue el anterior
        BRILLO.update({k: int(v) for k, v in self.letras["brillo"].items() if k in BRILLO})

    def renovado(self):
        """Los dibujos nuevos si la PC mandó otros; si no, None."""
        m = time.monotonic()
        if m - self.visto < 1:
            return None
        self.visto = m
        try:
            marca = os.stat(self.ruta).st_mtime
            if marca == self.marca:
                return None
            self.marca = marca
            print("dibujos nuevos", flush=True)
            return Dibujos(self.ruta)
        except Exception as e:  # archivo dañado: se queda con los que tiene
            print("dibujos:", e, flush=True)
            return None

    def t(self, texto):
        return self.textos.get(texto, texto)

    def texto(self, im, x, y, texto, estilo, color, centrado=False):
        """y es la línea de base."""
        tira, indice = self.im["letra_" + estilo], self.letras[estilo]
        signos = [indice.get(c) or indice.get("-") for c in texto]
        if centrado:
            x -= sum(s[2] for s in signos) / 2
        for desde, w, avance in signos:
            mascara = tira.crop((desde, 0, desde + w, tira.height))
            im.paste(color, (int(round(x)) - 2, y - self.tam[estilo]), mascara)
            x += avance


PRUEBA = ("12:34", 1, 1, 0, "", (20, 0, True, 10, 30, 50))


def reloj(hora, dia, mes, semana, ip, clima, dibujos=None):
    dibujos = dibujos or DIBUJOS
    t = dibujos.t
    TEXTO, LINEA, ACENTO = (dibujos.color[k] for k in ("TEXTO", "LINEA", "ACENTO"))
    im = dibujos.im["fondo"].copy()
    g = ImageDraw.Draw(im)
    hay = hora != "--:--"
    fecha = t("{0} {1} de {2}").format(t(DIAS[semana]), dia, t(MESES[mes - 1])) if hay else t("buscando la hora")
    dibujos.texto(im, 146, 112, hora, "hora", TEXTO, True)
    dibujos.texto(im, 146, 150, fecha, "fecha", ACENTO, True)
    if hay:  # cuánto pasó del día
        x = 18 + 444 * (int(hora[:2]) * 60 + int(hora[3:])) // 1440
        g.rectangle((18, 188, x, 190), fill=ACENTO)
        g.polygon([(x - 6, 180), (x + 6, 180), (x, 195)], fill=TEXTO)
    dibujos.texto(im, 300, 28, CIUDAD, "medio", TEXTO)
    if clima:
        temp, codigo, de_dia, mini, maxi, lluvia = clima
        texto, tipo = CODIGOS.get(codigo, ("sin datos", "nube"))
        icono = dibujos.im["%s_%d" % (tipo, de_dia)]
        im.paste(icono, (298, 42), icono)
        dibujos.texto(im, 372, 87, "%d°" % temp, "temp", TEXTO)
        dibujos.texto(im, 300, 122, t(texto).capitalize(), "medio", TEXTO)
        dibujos.texto(im, 300, 141, t("mín {}°   máx {}°").format(mini, maxi), "chico", LINEA)
        if lluvia is not None:
            dibujos.texto(im, 300, 159, t("lluvia {}%").format(lluvia), "chico", LINEA)
    else:
        dibujos.texto(im, 300, 80, t("sin datos del clima"), "chico", LINEA)
    dibujos.texto(im, 62, 258, "Nebula Pad", "medio", dibujos.color["PIE_TEXTO"], True)
    dibujos.texto(im, 225, 258, t("PC sin conectar"), "chico", dibujos.color["PIE_TEXTO"], True)
    dibujos.texto(im, 402, 258, ip or t("sin WiFi"), "chico", dibujos.color["PIE_LINEA"], True)
    return im.convert("RGBA").tobytes("raw", "BGRA")


DIBUJOS = Dibujos(BASE + "/nebula_dibujos.zip")


def datos_reloj(clima=None):
    t = time.localtime()
    # al encender no hay hora hasta que llega por internet
    return (time.strftime("%H:%M", t) if t.tm_year > 2024 else "--:--", t.tm_mday, t.tm_mon, t.tm_wday, mi_ip(), clima and clima.actual())


def calibracion():
    with open("/etc/pointercal") as f:
        return [int(v) for v in f.read().split()[:7]]


def a_pixel(cal, puntos, girada):
    """Punto medio del toque, en píxeles de la imagen tal como se la ve."""
    xs, ys = (sorted(p[i] for p in puntos) for i in (0, 1))
    x, y = xs[len(xs) // 2], ys[len(ys) // 2]
    px = (cal[0] * x + cal[1] * y + cal[2]) // cal[6]
    py = (cal[3] * x + cal[4] * y + cal[5]) // cal[6]
    return (W - 1 - px, H - 1 - py) if girada else (px, py)


def servir(srv, mem, largo):
    global DIBUJOS
    tactil = os.open("/dev/input/event0", os.O_RDONLY | os.O_NONBLOCK)
    pausados = [p for n in PAUSAR for p in pids(n)]
    con, buf, ultimo, en_pc, visto = None, b"", 0, False, None
    apretado, revisado, rebote, soltado = None, False, False, 0
    clima = Clima()
    brillo = Brillo()
    cal, pos, puntos = calibracion(), [0, 0], []
    girada, actual = os.path.exists(GIRAR), None
    previo = None

    def mostrar(cuadro):
        nonlocal actual
        actual = cuadro
        if girada:
            cuadro = Image.frombytes("RGBA", (W, H), cuadro).transpose(Image.ROTATE_180).tobytes()
        for i in range(largo // CUADRO):
            mem[i * CUADRO:(i + 1) * CUADRO] = cuadro

    try:
        for p in pausados:
            os.kill(p, signal.SIGSTOP)
        previo = mem[:]
        fcntl.ioctl(tactil, EVIOCGRAB, 1)
        while True:
            brillo.seguir()
            nuevos = DIBUJOS.renovado()
            if nuevos:
                DIBUJOS, visto = nuevos, None
            if not en_pc:
                ahora = datos_reloj(clima)
                if ahora != visto:
                    mostrar(reloj(*ahora))
                    visto = ahora
            listos = select.select([srv, tactil] + ([con] if con else []), [], [], 0.1 if apretado else 0.5)[0]
            t = time.monotonic()
            cortar = False
            if tactil in listos:
                try:
                    crudo = os.read(tactil, EVENTO.size * 64)
                except BlockingIOError:
                    crudo = b""
                for seg, micro, tipo, codigo, valor in EVENTO.iter_unpack(crudo):
                    if tipo == 3 and codigo in (0, 1):  # ABS_X, ABS_Y
                        pos[codigo] = valor
                    elif tipo == 0 and apretado and max(pos) < 4095:  # fin de una lectura
                        puntos.append(tuple(pos))
                    if (tipo, codigo) != (1, 330):  # BTN_TOUCH
                        continue
                    if valor:
                        if not apretado:
                            apretado, puntos, revisado = t, [], False
                            # hora del toque, no de la lectura: varios toques rápidos pueden leerse juntos
                            rebote = 0 <= seg + micro / 1e6 - soltado <= REBOTE
                            brillo.tocar()
                    elif apretado:
                        x, y = a_pixel(cal, puntos or [pos], girada)
                        print("toque", x, y, len(puntos), flush=True)
                        soltado = seg + micro / 1e6
                        if rebote:
                            pass  # rebote
                        elif con:
                            try:
                                con.sendall(b"T %d %d\n" % (x, y))
                            except OSError:
                                cortar = True
                        apretado = None
            if apretado and t - apretado >= MANTENER and not revisado:
                revisado = True
                x, y = a_pixel(cal, puntos or [pos], girada)
                if x > ZONA_GIRAR[0] and y < ZONA_GIRAR[1]:
                    print("girar", x, y, flush=True)
                    girada = not girada
                    if girada:
                        open(GIRAR, "w").close()
                    elif os.path.exists(GIRAR):
                        os.remove(GIRAR)
                    mostrar(actual)
                    apretado = None  # soltarlo ya no cuenta como toque
            if apretado and t - apretado >= SALIDA:
                return
            if srv in listos:
                nueva = srv.accept()[0]
                if con:
                    con.close()
                    listos = [x for x in listos if x is not con]
                con, buf, ultimo, cortar = nueva, b"", t, False
                con.settimeout(2)
            if con and con in listos:
                try:
                    parte = con.recv(262144)
                except OSError:
                    parte = b""
                cortar = cortar or not parte
                buf += parte
                cuadro = None
                while len(buf) >= 4 and not cortar:
                    n = struct.unpack_from("!I", buf)[0]
                    if n > 2 * CUADRO:
                        cortar = True
                    if len(buf) < 4 + n:
                        break
                    cuadro, buf = buf[4:4 + n], buf[4 + n:]
                if cuadro and not cortar:
                    try:
                        cuadro = zlib.decompress(cuadro)
                    except zlib.error:
                        cuadro = b""
                    if len(cuadro) == CUADRO:
                        mostrar(cuadro)
                        en_pc, ultimo = True, t
                    else:
                        cortar = True
            if con and (cortar or t - ultimo > ESPERA):
                con.close()
                con, en_pc, visto = None, False, None  # vuelve el reloj
    finally:
        brillo.poner(BRILLO["dia"])
        if previo is not None:
            mem[:] = previo
        os.close(tactil)
        for p in reversed(pausados):
            try:
                os.kill(p, signal.SIGCONT)
            except OSError:
                pass


def preparar_pantalla(fb):
    """Tras el arranque nadie más configura la pantalla: 32 bits, primer cuadro, luz encendida."""
    var = bytearray(160)
    fcntl.ioctl(fb, 0x4600, var)
    v = struct.unpack_from("8I", var)
    if v[4:7] != (0, 0, 32) or v[2:4] != (W, H * 2):
        print("ajusto pantalla", v, flush=True)
        struct.pack_into("8I", var, 0, W, H, W, H * 2, 0, 0, 32, 0)
        struct.pack_into("12I", var, 32, 16, 8, 0, 8, 8, 0, 0, 8, 0, 24, 8, 0)
        fcntl.ioctl(fb, 0x4601, var)
    for luz in os.listdir("/sys/class/backlight"):
        ruta = "/sys/class/backlight/%s/brightness" % luz
        with open(ruta) as f:
            brillo = int(f.read())
        if brillo < 40:
            with open(ruta, "w") as f:
                f.write("200")


def main():
    candado = open("/tmp/nebula_receptor.lock", "w")
    try:
        fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        if os.path.exists(PIDFILE):
            print("el reloj ya estaba activo")
            return
        raise SystemExit("hay otro panel usando la pantalla")
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", PUERTO))
    srv.listen(1)
    fb = os.open("/dev/fb0", os.O_RDWR)
    if FIJO:
        preparar_pantalla(fb)
    fijo = bytearray(80)
    fcntl.ioctl(fb, 0x4602, fijo)
    largo = struct.unpack_from("I", fijo, 20)[0]
    if struct.unpack_from("I", fijo, 44)[0] != W * 4 or largo < CUADRO:
        raise SystemExit("formato de pantalla inesperado")
    mem = mmap.mmap(fb, largo, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
    reloj(*datos_reloj())  # si algo falta, falla acá, antes de pausar nada
    sys.stdout.flush()
    if not FIJO:
        if os.fork():
            os._exit(0)
        os.setsid()
        nulo = os.open("/dev/null", os.O_RDONLY)
        log = os.open("/tmp/nebula_reloj.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        os.dup2(nulo, 0), os.dup2(log, 1), os.dup2(log, 2)
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, salir)
    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))
    try:
        servir(srv, mem, largo)
    finally:
        os.remove(PIDFILE)


main()
