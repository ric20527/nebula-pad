"""Avisos: muestra en el Pad que una IA espera tu respuesta, avisos de impresoras, calendario,
Pomodoro, terminal (nebula_avisar.py) y notificaciones de escritorio (D-Bus), además de órdenes remotas desde la app.
"""
import json, os, queue, re, shutil, socket, subprocess, threading, time
from pathlib import Path

from nebula_idioma import t
from nebula_plano import C, ancho, letra, mono, partir, recortar, titulo

RUTA = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "nebula-avisos.sock")
CODEX = Path.home() / ".codex/sessions"
DURA = 600     # se va solo a los 10 minutos
GUARDA = 1.0   # toques ignorados al aparecer, por si justo ibas a cambiar de página
ANCHO, LINEAS = 57, 9
PREGUNTAS = ("AskUserQuestion", "request_user_input")


def visible(texto):
    """Muestra tal cual solo letras latinas y signos comunes; el resto, como código."""
    r = []
    for c in texto.replace("\r\n", "\n").replace("\t", "    "):
        n = ord(c)
        r.append(c if c == "\n" or 32 <= n < 127 or 161 <= n < 384 and n != 173 else f"\\u{n:04x}")
    return "".join(r)


def detalle(pedido):
    d = pedido.get("tool_input")
    if not isinstance(d, dict):
        return json.dumps(d, ensure_ascii=False)
    if isinstance(d.get("questions"), list):
        return "\n".join(str(q.get("question", "")) for q in d["questions"] if isinstance(q, dict))
    partes = []
    for k, v in d.items():
        if k == "description":
            continue
        v = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        partes.append(v if k in ("command", "pedido") else f"{k}: {v}")
    return "\n".join(partes)


def lineas_desde(ruta, desde):
    """(posición, registro) de cada línea completa a partir de esa posición."""
    with open(ruta, "rb") as f:
        f.seek(desde)
        for linea in f:
            if not linea.endswith(b"\n"):
                return
            desde += len(linea)
            try:
                yield desde, json.loads(linea)
            except ValueError:
                yield desde, {}


class AvisoGeneral:
    """Aviso genérico: terminal (nebula_avisar.py), Pomodoro, calendario o notificación de escritorio."""
    herramienta = carpeta = ""

    def __init__(self, titulo_, lineas, pie="Aviso", dura=30, tono="acento", origen=""):
        self.titulo = visible(str(titulo_))[:60]
        self.herramienta = visible(str(origen))[:40] if origen else ""
        if isinstance(lineas, str):
            lineas = [lineas] if lineas.strip() else []
        self.lineas = [r for q in lineas for r in partir(visible(str(q)).replace("\n", " "), letra(20), 450) if r]
        self.pie = pie
        self._tono = tono
        self.desde, self.visto, self.dura = time.monotonic(), None, float(dura)

    @property
    def color(self):
        return C.AMBAR if self._tono == "ambar" else C.ROJO if self._tono == "rojo" else C.ACENTO

    def respondido(self):
        return time.monotonic() - self.desde > self.dura


class AvisoImpresora:
    """Mismo trato que Aviso, para una impresora."""
    pie, color = "Fijate en la impresora", property(lambda s: C.ACENTO)
    herramienta = carpeta = ""

    def __init__(self, nombre, que, lineas, resuelto):
        self.titulo = visible(f"{nombre} {t(que)}")
        self.lineas = [r for q in lineas for r in partir(visible(q).replace("\n", " "), letra(20), 450)]
        self.desde, self.visto, self.resuelto = time.monotonic(), None, resuelto
        # lo que terminó se olvida solo; una pausa o una falla queda hasta que la atiendas
        self.dura = DURA if que == "terminó" else float("inf")

    def respondido(self):
        return self.resuelto() or time.monotonic() - self.desde > self.dura


class Aviso:
    pie, color = "Respondé en la PC", property(lambda s: C.AMBAR)

    def __init__(self, pedido):
        self.ia = pedido["ia"]
        nombre = str(pedido.get("tool_name") or "?")
        self.titulo = t("{} te pregunta algo" if nombre in PREGUNTAS else "{} pide permiso").format(self.ia)
        self.herramienta = visible(nombre).replace("\n", " ")
        self.carpeta = visible(str(pedido.get("cwd") or "")).replace("\n", " ")
        self.lineas = [r[i:i + ANCHO] for r in visible(detalle(pedido)).split("\n") for i in range(0, len(r) or 1, ANCHO)]
        self.desde = time.monotonic()
        self.visto = None  # cuándo se mostró
        self.registro = pedido.get("transcript_path")
        self.posicion = pedido.get("posicion")
        self.id = None
        try:
            if self.posicion is None:
                self.posicion = os.path.getsize(self.registro)
                if self.ia == "Claude":
                    self._buscar_id(pedido)
        except (OSError, TypeError):
            self.registro = None

    def _buscar_id(self, pedido):
        """Encuentra el pedido en el registro de Claude, para no confundirlo con otro simultáneo."""
        inicio = max(0, self.posicion - 1_000_000)
        for _, o in lineas_desde(self.registro, inicio):
            for b in contenido(o):
                if b.get("type") == "tool_use" and b.get("name") == pedido.get("tool_name") and b.get("input") == pedido.get("tool_input"):
                    self.id = b.get("id")

    def respondido(self):
        """¿Ya hay resultado en el registro de la sesión?"""
        if time.monotonic() - self.desde > DURA:
            return True
        if not self.registro:
            return False
        for self.posicion, o in lineas_desde(self.registro, self.posicion):
            if self.ia == "Codex":
                if fin_codex(o):
                    return True
            elif any(b.get("type") == "tool_result" and self.id in (None, b.get("tool_use_id")) for b in contenido(o)):
                return True
        return False


def contenido(o):
    m = o.get("message") if isinstance(o, dict) else None
    c = m.get("content") if isinstance(m, dict) else None
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def fin_codex(o):
    p = o.get("payload") if isinstance(o, dict) else None
    tipo = str(p.get("type")) if isinstance(p, dict) else ""
    if tipo in ("task_complete", "turn_aborted"):
        return True
    # "Script running": el pedido sigue abierto y Codex solo dejó de esperarlo por un rato
    return tipo.endswith("_call_output") and "Script running with cell ID" not in str(p.get("output"))[:200]


def pedido_codex(o):
    """Pedido de acceso a carpetas o red dentro del registro de Codex, o None."""
    p = o.get("payload") if isinstance(o, dict) else None
    if not isinstance(p, dict) or p.get("type") not in ("function_call", "custom_tool_call"):
        return None
    texto = str(p.get("input") or p.get("arguments") or "")
    if p.get("name") != "request_permissions" and "tools.permissions__request_permissions(" not in texto:
        return None
    motivo = re.search(r'"?reason"?\s*:\s*(["\'`])((?:\\.|(?!\1).)*)\1', texto, re.S)
    rutas = list(dict.fromkeys(re.findall(r'["\'`](/[^"\'`\n]*)["\'`]', texto)))
    partes = [t("Acceso a: {}").format(", ".join(rutas))] if rutas else []
    partes.append(motivo.group(2).replace('\\"', '"').replace("\\n", "\n") if motivo else texto)
    return {"ia": "Codex", "tool_name": t("Pide acceso"), "tool_input": {"pedido": "\n".join(partes)}}


class Permisos:
    def __init__(self, avisos_escritorio=False):
        self.pendientes, self._leido = [], {}
        self.ordenes = queue.Queue()
        self.avisos_escritorio = bool(avisos_escritorio)
        self._dbus_proc = None
        self.lector, self._campana = os.pipe()  # despierta al bucle del panel
        os.set_blocking(self.lector, False)
        prueba = socket.socket(socket.AF_UNIX)
        try:
            prueba.connect(RUTA)
            raise SystemExit("Ya hay otro panel abierto.")
        except OSError:
            Path(RUTA).unlink(missing_ok=True)
        finally:
            prueba.close()
        s = socket.socket(socket.AF_UNIX)
        s.bind(RUTA)
        os.chmod(RUTA, 0o600)
        s.listen(8)
        threading.Thread(target=self._aceptar, args=(s,), daemon=True).start()
        threading.Thread(target=self._vigilar, daemon=True).start()
        threading.Thread(target=self._vigilar_escritorio, daemon=True).start()

    def _despertar(self):
        try:
            os.write(self._campana, b"!")
        except OSError:
            pass

    def _agregar(self, aviso):
        self.pendientes.append(aviso)
        print(f"Aviso: {aviso.titulo} · {aviso.herramienta}".rstrip(" ·"), flush=True)
        self._despertar()

    def impresora(self, *a):
        self._agregar(AvisoImpresora(*a))

    def general(self, titulo_, lineas, pie="Aviso", dura=30, tono="acento", origen=""):
        self._agregar(AvisoGeneral(titulo_, lineas, pie=pie, dura=dura, tono=tono, origen=origen))

    def _quitar(self, aviso):
        if aviso in self.pendientes:
            self.pendientes.remove(aviso)
            self._despertar()

    def _aceptar(self, s):
        while True:
            con = s.accept()[0]
            threading.Thread(target=self._atender, args=(con,), daemon=True).start()

    def _atender(self, con):
        try:
            with con:
                con.settimeout(3)
                datos = b""
                while not datos.endswith(b"\n"):
                    parte = con.recv(65536)
                    if not parte or len(datos) > 8_000_000:
                        return
                    datos += parte
            msg = json.loads(datos)
            if isinstance(msg, dict) and msg.get("control"):
                self.ordenes.put(msg)
                self._despertar()
            elif isinstance(msg, dict) and msg.get("tipo") == "aviso":
                self.general(msg.get("titulo") or t("Aviso"),
                             msg.get("lineas") or ([msg["texto"]] if msg.get("texto") else []),
                             pie=msg.get("pie") or "Aviso",
                             dura=max(5, min(600, int(msg.get("dura") or 30))),
                             tono=msg.get("tono") or "acento",
                             origen=msg.get("origen") or "")
            else:
                self._agregar(Aviso(msg))
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            print("aviso:", repr(e), flush=True)

    def _vigilar(self):
        while True:
            for a in list(self.pendientes):
                try:
                    listo = a.respondido()
                except OSError:
                    listo = True
                if listo:
                    self._quitar(a)
            try:
                self._mirar_codex()
            except OSError:
                pass
            time.sleep(1)

    def _vigilar_escritorio(self):
        """Escucha org.freedesktop.Notifications.Notify cuando está activado en la configuración."""
        if not shutil.which("dbus-monitor"):
            return
        while True:
            if not self.avisos_escritorio:
                time.sleep(2)
                continue
            proc = None
            try:
                proc = subprocess.Popen(
                    ["dbus-monitor", "--session", "interface='org.freedesktop.Notifications',member='Notify'"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
                self._dbus_proc = proc
                capturando, cadenas = False, []
                for linea in proc.stdout:
                    if not self.avisos_escritorio:
                        break
                    if "member=Notify" in linea:
                        capturando, cadenas = True, []
                        continue
                    if not capturando:
                        continue
                    m = re.match(r'\s+string "(.*)"$', linea)
                    if m:
                        cadenas.append(m.group(1))
                        # Notify(app_name, replaces_id, app_icon, summary, body, ...) -> strings: [app, icon, summary, body]
                        if len(cadenas) >= 4:
                            app, _, resumen, cuerpo = cadenas[:4]
                            capturando, cadenas = False, []
                            if resumen and app.lower() not in ("nebula", "gnome-shell-volume"):
                                self.general(resumen, [cuerpo] if cuerpo else [], pie="Notificación", dura=15, tono="acento", origen=app or t("Notificación"))
                    elif linea.startswith(("method ", "signal ")):
                        capturando, cadenas = False, []
            except Exception as e:
                print("escritorio:", e, flush=True)
            finally:
                if proc:
                    try:
                        proc.terminate()
                        proc.wait(2)
                    except Exception:
                        pass
                self._dbus_proc = None
            time.sleep(3)

    def _mirar_codex(self):
        for f in CODEX.glob("*/*/*/rollout-*.jsonl"):
            e = f.stat()
            desde = self._leido.get(f)
            if desde is None:  # al abrir el panel, solo importa lo reciente
                desde = 0 if time.time() - e.st_mtime < DURA else e.st_size
            abierto = None
            for desde, o in lineas_desde(f, desde) if e.st_size > desde else ():
                p = pedido_codex(o)
                if p:
                    abierto = {**p, "transcript_path": str(f), "posicion": desde}
                elif abierto and fin_codex(o):
                    abierto = None
            self._leido[f] = desde
            if abierto:
                self._agregar(Aviso(abierto))

    def actual(self):
        return next(iter(list(self.pendientes)), None)

    def tocar(self, aviso):
        """Cierra el aviso que estaba en pantalla. En la PC no cambia nada."""
        if aviso.visto is not None and time.monotonic() - aviso.visto >= GUARDA:
            self._quitar(aviso)


def enviar_mensaje(payload):
    """Envía un mensaje JSON al panel en marcha (para CLI o app)."""
    s = socket.socket(socket.AF_UNIX)
    try:
        s.settimeout(2)
        s.connect(RUTA)
        s.sendall(json.dumps(payload, ensure_ascii=False).encode() + b"\n")
        return True
    except OSError:
        return False
    finally:
        s.close()


def dibujar_aviso(p, a, cuantos):
    if p.f != "plano":
        p.zonas((5, 43, 475, 238))
    if p.f == "laboratorio":
        p.giro = C.PIE_LINEA
    p.caja(5, 5, 432, 40, a.color)
    p.texto(15, 23, recortar(t("{}  (1 de {})").format(a.titulo, cuantos) if cuantos > 1 else a.titulo, titulo(21), 408), titulo(21), C.BASE, "lm")
    y = 64
    if a.herramienta or a.carpeta:
        nombre = recortar(a.herramienta, titulo(16), 250)
        p.texto(14, y - 5, nombre, titulo(16), C.ACENTO)
        carpeta, lugar = a.carpeta, 452 - ancho(nombre, titulo(16)) - 18
        if ancho(carpeta, letra(13)) > lugar:  # se ve el final, que es lo que distingue
            while carpeta and ancho("…" + carpeta, letra(13)) > lugar:
                carpeta = carpeta[1:]
            carpeta = "…" + carpeta
        p.texto(466, y - 5, carpeta, letra(13), C.LINEA, "rs")
        y += 18
    lineas = a.lineas if len(a.lineas) <= LINEAS else a.lineas[:LINEAS - 1] + [t("… sigue en la PC")]
    grande = not a.carpeta and len(lineas) <= 5  # avisos cortos (impresora, Pomodoro, terminal, calendario)
    for i, renglon in enumerate(lineas):
        if grande:
            p.texto(15, y + 12 + i * 28, recortar(renglon, letra(20), 450), letra(20))
        else:
            p.texto(14, y + i * 17, renglon, mono(14))
    p.rotulo([(215, t(a.pie), titulo(15), a.color), (0, t("tocá la pantalla para cerrar"), letra(14), C.LINEA)])
