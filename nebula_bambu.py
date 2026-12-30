"""Estado, cámara en vivo y control básico (luz y pausa) de impresoras Bambu Lab por red local.

Funciona sin activar el modo Solo LAN (no se pierde Bambu Handy ni la nube).
La configuración la escribe nebula_impresoras.py en ~/.config/nebula/impresoras.json. El
código de acceso se envía únicamente a la impresora cuyo certificado se guardó ahí.
"""
import ftplib, hashlib, io, json, os, queue, re, socket, ssl, struct, threading, time, zlib
from pathlib import Path

from PIL import Image

from nebula_idioma import t

CONFIG = Path.home() / ".config/nebula/impresoras.json"
CACHE = Path.home() / ".cache/nebula"  # imágenes de los últimos modelos
PUERTO_ESTADO, PUERTO_ARCHIVOS, PUERTO_CAMARA = 8883, 990, 6000
CANCELADA = 0x0300400C  # la canceló una persona: no es una falla
ETAPAS = {1: "nivelando la cama", 2: "calentando la cama", 4: "cambiando filamento", 6: "sin filamento",
          7: "calentando la boquilla", 8: "calibrando", 9: "revisando la cama", 10: "revisando la 1.ª capa",
          13: "buscando el inicio", 14: "limpiando la boquilla"}
ESTADOS = {"IDLE": "libre", "INIT": "iniciando", "PREPARE": "preparando", "SLICING": "preparando",
           "RUNNING": "imprimiendo", "PAUSE": "en pausa", "FINISH": "terminó", "FAILED": "falló"}


class Rechazado(Exception):
    pass


class SinImagen(Exception):
    """El archivo no la trae: no tiene sentido insistir."""


# certificado propio de cada impresora: en vez de validarlo, se compara su huella
TLS = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
TLS.check_hostname, TLS.verify_mode = False, ssl.CERT_NONE


def conectar(ip, puerto, huella=None, espera=8):
    """Conexión TLS. Con huella, corta si no es la impresora guardada, antes de enviar nada."""
    crudo = socket.create_connection((ip, puerto), espera)
    try:
        s = TLS.wrap_socket(crudo)
    except BaseException:
        crudo.close()
        raise
    if huella and hashlib.sha256(s.getpeercert(True)).hexdigest() != huella:
        s.close()
        raise Rechazado("no es la misma impresora")
    return s


class Archivos(ftplib.FTP):
    """Los archivos de la impresora (FTP sobre TLS), solo para leer."""

    def __init__(self, ip, huella, codigo, puerto=PUERTO_ARCHIVOS):
        super().__init__(timeout=20)
        self.huella = huella
        self.sock = conectar(ip, puerto, huella, 20)
        self.host, self.af = ip, self.sock.family
        self.file = self.sock.makefile("r", encoding=self.encoding)
        try:
            self.welcome = self.getresp()
            self.login("bblp", codigo)
            self.voidcmd("PBSZ 0")
            self.voidcmd("PROT P")
        except BaseException:
            self.close()
            raise

    def ntransfercmd(self, cmd, rest=None):
        con, n = super().ntransfercmd(cmd, rest)
        try:
            con = TLS.wrap_socket(con, session=self.sock.session)
            if hashlib.sha256(con.getpeercert(True)).hexdigest() != self.huella:
                raise Rechazado("no es la misma impresora")
        except BaseException:
            con.close()
            raise
        return con, n

    def modelo(self, ruta, placa=""):
        """PNG del modelo. Está al principio del .3mf: se corta ahí, porque bajarlo entero satura
        la red de la impresora y esta deja de informar por un rato. Después hay que cerrar."""
        self.voidcmd("TYPE I")
        b = b""
        with self.transfercmd("RETR " + ruta) as con:
            while len(b) < 1_500_000:
                p = con.recv(16384)
                b += p
                png = imagen_en(b, placa, not p)
                if png:
                    return png
                if not p:
                    if b"PK\x05\x06" not in b[-70_000:]:  # un .3mf completo termina con esa marca
                        raise OSError("la impresora todavía está recibiendo el archivo")
                    break
                time.sleep(0.02)
        raise SinImagen("el archivo no la trae al principio")

    def listar(self, carpeta):
        b = io.BytesIO()
        with self.transfercmd("NLST " + carpeta) as con:
            while p := con.recv(65536):
                b.write(p)
        self.voidresp()
        return [os.path.basename(x) for x in b.getvalue().decode(errors="replace").splitlines()]

    def encontrar(self, nombres):
        """Ruta del .3mf que lleva el nombre de la impresión. Nunca adivina con otro archivo."""
        buscados = [x for x in map(clave, nombres) if x and not re.fullmatch(r"plate\d*", x)]
        for carpeta in ("/", "/cache/", "/model/"):
            try:
                hay = self.listar(carpeta)
            except ftplib.Error:
                continue
            for b in buscados:
                for f in hay:
                    if f.lower().endswith(".3mf") and clave(f) == b:
                        return carpeta + f
        raise OSError("no encontré el archivo en la impresora")


def sin_extension(n):
    return re.sub(r"(\.gcode)?(\.3mf)?$", "", n)


def clave(n):
    """Nombre comparable: la impresora cambia espacios y signos al guardarlo."""
    return re.sub(r"[\W_]+", "", sin_extension(n)).lower()


ENTRADA = re.compile(rb"PK\x03\x04.{4}(..).{16}(..)(..)Metadata/plate_(\d+)\.(png|gcode)", re.S)


def imagen_en(b, placa, fin):
    """Busca la imagen en el comienzo de un .3mf (un zip). None si todavía falta leer."""
    fotos, cortada = {}, None
    for m in ENTRADA.finditer(b):
        metodo, nombre, extra = (int.from_bytes(m.group(i), "little") for i in (1, 2, 3))
        n = m.group(4).decode()
        if m.group(5) == b"gcode":  # después de las imágenes: dice qué placa se imprime
            cortada = n
            break
        if nombre != len(f"Metadata/plate_{n}.png"):
            continue
        d = b[m.start() + 30 + nombre + extra:]
        if metodo == 8:
            d = zlib.decompressobj(-15).decompress(d, 20_000_000)
        i = d.find(b"IEND\xaeB`\x82")
        if i > 0 and d.startswith(b"\x89PNG"):
            fotos[n] = d[:i + 8]
    if str(placa) in fotos:
        return fotos[str(placa)]
    if cortada or fin:
        return fotos.get(cortada) or (next(iter(fotos.values())) if len(fotos) == 1 else None)
    return None


# --- MQTT, solo lo necesario para leer ---
def _texto(t):
    t = t.encode()
    return struct.pack("!H", len(t)) + t


def _paquete(tipo, cuerpo=b""):
    n, largo = len(cuerpo), b""
    while True:
        n, b = divmod(n, 128)
        largo += bytes([b | (128 if n else 0)])
        if not n:
            return bytes([tipo]) + largo + cuerpo


class Mqtt:
    def __init__(self, ip, huella, serie, codigo, puerto=PUERTO_ESTADO):
        self.s, self.buf = conectar(ip, puerto, huella), b""
        try:
            self.s.sendall(_paquete(0x10, _texto("MQTT") + b"\x04\xc2" + struct.pack("!H", 60)
                                    + _texto("nebula-" + os.urandom(4).hex()) + _texto("bblp") + _texto(codigo)))
            tipo, cuerpo = self.recibir(10)
            if tipo >> 4 != 2 or len(cuerpo) < 2:
                raise OSError("respuesta desconocida")
            if cuerpo[1]:
                raise Rechazado("código rechazado")
            self.s.sendall(_paquete(0x82, b"\x00\x01" + _texto(f"device/{serie}/report") + b"\x00"))
            # la A1 manda solo lo que cambia: pide el estado completo una vez por conexión
            pedido = {"pushing": {"sequence_id": "0", "command": "pushall", "version": 1, "push_target": 1}}
            self.s.sendall(_paquete(0x30, _texto(f"device/{serie}/request") + json.dumps(pedido).encode()))
        except BaseException:
            self.s.close()
            raise

    def latido(self):
        self.s.sendall(_paquete(0xC0))

    def publicar(self, serie, payload):
        self.s.sendall(_paquete(0x30, _texto(f"device/{serie}/request") + json.dumps(payload).encode()))

    def recibir(self, espera):
        """(tipo, cuerpo) del próximo paquete; None si no llegó completo en ese tiempo."""
        fin = time.monotonic() + espera
        while True:
            n = m = 0
            for i, b in enumerate(self.buf[1:5]):
                n |= (b & 127) << 7 * i
                if b < 128:
                    m = i + 2
                    break
            if n > 5_000_000:
                raise OSError("mensaje demasiado grande")
            if m and len(self.buf) >= m + n:
                r = self.buf[0], self.buf[m:m + n]
                self.buf = self.buf[m + n:]
                return r
            falta = fin - time.monotonic()
            if falta <= 0:
                return None
            self.s.settimeout(falta)
            try:
                p = self.s.recv(65536)
            except (TimeoutError, ssl.SSLWantReadError):
                return None
            if not p:
                raise OSError("se cortó la conexión")
            self.buf += p

    def informe(self, espera):
        """Contenido "print" del próximo mensaje, {} si era otra cosa, None si no llegó nada."""
        r = self.recibir(espera)
        if r is None:
            return None
        tipo, c = r
        if tipo >> 4 != 3 or len(c) < 2:
            return {}
        i = 2 + struct.unpack("!H", c[:2])[0] + (2 if tipo & 6 else 0)
        try:
            p = json.loads(c[i:]).get("print")
        except (ValueError, AttributeError):
            return {}
        return p if isinstance(p, dict) else {}

    def cerrar(self):
        self.s.close()


def entero(v, otro=0):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return otro


class Camara:
    """Flujo de cámara en vivo por puerto 6000 (TLS JPEG de A1/P1). Solo se conecta cuando se mira."""
    VENCE = 8  # segundos: una foto más vieja ya no es "en vivo"

    def __init__(self, c):
        self.c = c
        self.imagen = None
        self.estado = ""
        self._lock = threading.Lock()
        self._visto = self._foto_t = 0.0
        self._hilo = None
        self._detener = threading.Event()

    def ver(self):
        """Marca actividad y devuelve (imagen_PIL_o_None, estado_texto)."""
        with self._lock:
            self._visto = time.monotonic()
            if not self._hilo or not self._hilo.is_alive():
                self._detener.clear()
                self.imagen, self.estado = None, "Conectando cámara…"
                self._hilo = threading.Thread(target=self._bucle, daemon=True)
                self._hilo.start()
            if self.imagen is not None and time.monotonic() - self._foto_t > self.VENCE:
                self.imagen, self.estado = None, "Cámara no disponible"
            return self.imagen, self.estado

    def cerrar(self):
        with self._lock:
            self._visto = 0.0
            self._detener.set()

    def _bucle(self):
        ip, huella, codigo = self.c["ip"], self.c["huella"], self.c["codigo"]
        puerto = self.c.get("puerto_camara", PUERTO_CAMARA)
        while not self._detener.is_set() and time.monotonic() - self._visto < 4.5:
            s = None
            try:
                s = conectar(ip, puerto, huella, 6)
                s.settimeout(4)
                auth = bytearray(80)
                struct.pack_into("<IIII", auth, 0, 0x40, 0x3000, 0, 0)
                auth[16:20] = b"bblp"
                cod = codigo.encode()[:32]
                auth[48:48 + len(cod)] = cod
                s.sendall(auth)
                while not self._detener.is_set() and time.monotonic() - self._visto < 4.5:
                    hdr = self._leer_n(s, 16)
                    if not hdr:
                        break
                    tam = struct.unpack_from("<I", hdr, 0)[0]
                    if not 100 < tam < 5_000_000:
                        break
                    datos = self._leer_n(s, tam)
                    if not datos:
                        break
                    try:
                        im = Image.open(io.BytesIO(datos)).convert("RGB")
                        im.load()
                    except Exception:
                        continue
                    with self._lock:
                        self.imagen, self.estado, self._foto_t = im, "", time.monotonic()
                if not self._detener.is_set() and time.monotonic() - self._visto < 4.5:
                    raise OSError("se cortó la conexión")  # avisa y espera antes de reintentar
            except Exception as e:
                with self._lock:
                    if self.imagen is None:
                        self.estado = "Cámara no disponible"
                print(f"{self.c['nombre']}: cámara ({type(e).__name__}: {e})", flush=True)
                self._detener.wait(2.5)
            finally:
                if s:
                    try:
                        s.close()
                    except OSError:
                        pass

    def _leer_n(self, s, n):
        buf, llego = bytearray(), time.monotonic()
        while len(buf) < n:
            if time.monotonic() - llego > self.VENCE:
                raise TimeoutError("dejó de mandar imagen")  # se vuelve a conectar
            if self._detener.is_set() or time.monotonic() - self._visto >= 4.5:
                return None
            try:
                parte = s.recv(min(65536, n - len(buf)))
            except (TimeoutError, ssl.SSLWantReadError):
                continue
            if not parte:
                return None
            buf.extend(parte)
            llego = time.monotonic()
        return bytes(buf)


class Impresora:
    def __init__(self, c, avisar):
        self.c, self.nombre, self.avisar = c, c["nombre"], avisar
        self.crudo, self.conectada, self.motivo, self.recibido = {}, False, "conectando", 0
        self.imagen, self.sin_imagen = None, "buscando imagen"
        self.detenida = False  # alguien mandó detener la impresión
        self.luz = None  # True/False/None
        self.camara = Camara(c)
        self._ordenes = queue.Queue()
        self._seq = 100
        threading.Thread(target=self._estado, daemon=True).start()
        threading.Thread(target=self._buscar_imagen, daemon=True).start()

    def _enviar(self, payload):
        self._ordenes.put(payload)

    def alternar_luz(self):
        nuevo = "off" if self.luz else "on"
        self.luz = (nuevo == "on")
        self._seq += 1
        self._enviar({"system": {
            "sequence_id": str(self._seq), "command": "ledctrl", "led_node": "chamber_light",
            "led_mode": nuevo, "led_on_time": 500, "led_off_time": 500, "loop_times": 1, "interval_time": 1000,
        }})

    def pausar_o_seguir(self):
        estado = self.crudo.get("gcode_state")
        if estado == "RUNNING":
            cmd = "pause"
        elif estado == "PAUSE":
            cmd = "resume"
        else:
            return False
        self._seq += 1
        self._enviar({"print": {"sequence_id": str(self._seq), "command": cmd}})
        return True

    # --- estado ---
    def _estado(self):
        fallos = 0
        while True:
            m = None
            try:
                m = Mqtt(self.c["ip"], self.c["huella"], self.c["serie"], self.c["codigo"], self.c.get("puerto", PUERTO_ESTADO))
                fallos, ultimo, latido = 0, time.monotonic(), time.monotonic()
                while time.monotonic() - ultimo < 100:
                    while not self._ordenes.empty():
                        m.publicar(self.c["serie"], self._ordenes.get_nowait())
                    p = m.informe(0.6)
                    if p is not None:
                        ultimo = time.monotonic()
                    if p and p.get("command") == "stop":
                        self.detenida = True
                    if p and p.get("command", "push_status") == "push_status":
                        self._recibir(p)
                    if time.monotonic() - latido > 20:
                        m.latido()
                        latido = time.monotonic()
                motivo = "no responde"
            except Rechazado as e:
                motivo, fallos = str(e), 20
            except (OSError, struct.error) as e:
                motivo = "apagada o sin red"
            finally:
                if m:
                    m.cerrar()
            self.conectada, self.motivo = False, motivo
            fallos += 1
            time.sleep(min(60, 5 * fallos) if fallos < 20 else 600)

    def _recibir(self, p):
        antes, error_antes = self.crudo.get("gcode_state"), entero(self.crudo.get("print_error"))
        self.crudo = {**self.crudo, **p}
        for item in self.crudo.get("lights_report") or ():
            if isinstance(item, dict) and item.get("node") == "chamber_light":
                self.luz = item.get("mode") == "on"
        self.conectada, self.recibido = True, time.time()
        ahora, error = self.crudo.get("gcode_state"), entero(self.crudo.get("print_error"))
        archivo = self.archivo()
        codigo = [t("Código {}").format(f"{error >> 16:04X}-{error & 0xFFFF:04X}")] if error else []
        if ahora != antes:
            if ahora != "FAILED":
                self.detenida = False
            if ahora == "PAUSE":
                etapa = ETAPAS.get(entero(self.crudo.get("stg_cur"), -1))
                self._avisar("está en pausa", [archivo] + ([t(etapa).capitalize()] if etapa else []) + codigo,
                             lambda: self.crudo.get("gcode_state") != "PAUSE")
            elif antes and ahora == "FINISH":
                self._avisar("terminó", [archivo], lambda: self.crudo.get("gcode_state") != "FINISH")
            elif antes and ahora == "FAILED" and error != CANCELADA and not self.detenida:
                self._avisar("falló", [archivo] + codigo, lambda: self.crudo.get("gcode_state") != "FAILED")
        elif antes and error and error != error_antes and error != CANCELADA and ahora in ("RUNNING", "PREPARE"):
            self._avisar("tiene un error", [archivo] + codigo, lambda: entero(self.crudo.get("print_error")) != error)

    def _avisar(self, que, lineas, resuelto):
        if self.avisar:
            self.avisar(self.nombre, que, [x for x in lineas if x], resuelto)

    def archivo(self):
        return sin_extension(str(self.crudo.get("subtask_name") or os.path.basename(str(self.crudo.get("gcode_file") or ""))))

    def ver(self):
        """Lo que se muestra en pantalla."""
        c = self.crudo
        e = c.get("gcode_state")
        texto = ESTADOS.get(e, str(e or "leyendo").lower())
        if e == "FAILED" and (self.detenida or entero(c.get("print_error")) in (0, CANCELADA)):
            texto = "cancelada" if self.detenida or c.get("print_error") else "detenida"
        if e in ("RUNNING", "PREPARE"):
            texto = ETAPAS.get(entero(c.get("stg_cur"), -1), texto)
        falta = entero(c.get("mc_remaining_time")) * 60
        return dict(nombre=self.nombre, conectada=self.conectada and bool(e), estado=texto if self.conectada else self.motivo,
                    codigo=e, activa=e in ("RUNNING", "PREPARE", "PAUSE"), archivo=self.archivo(),
                    pct=100 if e == "FINISH" else max(0, min(100, entero(c.get("mc_percent")))),
                    falta=falta, termina=self.recibido + falta, capa=entero(c.get("layer_num")), capas=entero(c.get("total_layer_num")),
                    boquilla=entero(c.get("nozzle_temper")), cama=entero(c.get("bed_temper")), luz=self.luz)

    # --- imagen del modelo: viene dentro del archivo que se imprime ---
    def _trabajo(self):
        """Identifica la impresión actual; None si no hay ninguna."""
        c = self.crudo
        if not self.conectada or c.get("gcode_state") not in ("PREPARE", "RUNNING", "PAUSE", "FINISH", "FAILED"):
            return None
        return tuple(str(c.get(k) or "") for k in ("subtask_name", "gcode_file", "task_id", "plate_idx"))

    def _buscar_imagen(self):
        actual, intentos, proximo = None, 0, 0
        while True:
            time.sleep(1)
            t = self._trabajo()
            if t is None and not self.conectada:
                continue  # un corte de red no borra la imagen
            if t != actual:
                actual, intentos, proximo = t, 0, 0
                self.imagen, self.sin_imagen = None, "buscando imagen"
            if not t or self.imagen or intentos >= 5 or time.monotonic() < proximo:
                continue
            try:
                im = self._leer_imagen(t)
                if self._trabajo() in (t, None):
                    self.imagen = im
            except Exception as e:  # sin imagen el resto sigue igual
                intentos = 5 if isinstance(e, SinImagen) else intentos + 1
                proximo = time.monotonic() + 60  # al empezar, el archivo puede no estar todavía
                if intentos == 5:
                    self.sin_imagen = "sin imagen"
                if intentos in (1, 5):
                    print(f"{self.nombre}: sin imagen del modelo ({type(e).__name__}: {e})", flush=True)

    def _leer_imagen(self, trabajo):
        guardada = CACHE / (hashlib.sha256("|".join((self.c["serie"],) + trabajo).encode()).hexdigest()[:24] + ".png")
        if not guardada.exists():
            nombre, archivo, _, placa = trabajo
            n = re.search(r"plate_(\d+)", archivo)
            f = Archivos(self.c["ip"], self.c["huella"], self.c["codigo"], self.c.get("puerto_archivos", PUERTO_ARCHIVOS))
            try:
                png = f.modelo(f.encontrar([nombre, os.path.basename(archivo)]), n.group(1) if n else placa)
            finally:
                f.close()
            Image.open(io.BytesIO(png)).verify()
            CACHE.mkdir(parents=True, exist_ok=True)
            guardada.write_bytes(png)
            for viejo in sorted(CACHE.glob("*.png"), key=lambda p: p.stat().st_mtime)[:-20]:
                viejo.unlink(missing_ok=True)
        return Image.open(guardada).convert("RGBA")


class Impresoras:
    def __init__(self, avisar=None):
        self.elegida = None  # la que se ve en pantalla completa
        self.vista = "camara"  # "camara" | "modelo"
        self.confirmar_pausa = 0.0  # timestamp hasta cuándo vale el 2.º toque de pausa/seguir
        self.avisar = avisar
        try:
            lista = json.loads(CONFIG.read_text())
        except (OSError, ValueError):
            lista = []
        self.lista = [Impresora(c, self._avisar) for c in lista[:2]]

    def cerrar_camaras(self):
        for q in self.lista:
            if hasattr(q, "camara"):
                q.camara.cerrar()

    def _avisar(self, *a):
        if self.avisar:
            self.avisar(*a)
