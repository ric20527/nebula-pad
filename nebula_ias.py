"""Estado de las IAs de esta PC, leído de archivos y servicios locales.

Usa dos claves, solo para leer y sin guardarlas ni mostrarlas:
- la sesión de Claude Code, que se envía únicamente a api.anthropic.com; nunca se renueva desde acá
- la clave temporal de Antigravity, que solo va a su servidor en esta misma PC
La lectura de cuotas sigue la idea de PhoneBox (MIT, github.com/ersinkoc/phonebox).
"""
import json, os, ssl, threading, time, urllib.error, urllib.request
from datetime import datetime
from pathlib import Path

import psutil

from nebula_idioma import t

CASA = Path.home()
CLAUDE = CASA / ".claude/projects"
CODEX = CASA / ".codex/sessions"
ANTIGRAVITY = CASA / ".gemini/antigravity/conversations"
CREDENCIAL = CASA / ".claude/.credentials.json"
USO_CLAUDE = "https://api.anthropic.com/api/oauth/usage"
DEMONIO = CASA / ".gemini/antigravity/daemon"
RADIANCE = "http://127.0.0.1:8000"
ACTIVA = 90  # segundos desde la última escritura para considerarla trabajando


def modificado(p):
    try:
        return p.stat().st_mtime
    except OSError:
        return 0


class Claude:
    """Tokens de hoy, de los registros de Claude Code. Lee solo lo que se agregó desde la vez anterior."""

    def __init__(self):
        self.dia, self.leido, self.usos = None, {}, {}

    def leer(self):
        ahora = datetime.now()
        inicio = ahora.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        if self.dia != ahora.date():
            self.dia, self.leido, self.usos = ahora.date(), {}, {}
        ultima = activas = 0
        for f in CLAUDE.glob("**/*.jsonl"):
            m = modificado(f)
            ultima = max(ultima, m)
            activas += time.time() - m < ACTIVA and "subagents" not in f.parts
            if m >= inicio:
                self._sumar(f, inicio)
        return dict(entrada=sum(u[0] for u in self.usos.values()), salida=sum(u[1] for u in self.usos.values()),
                    activas=activas, ultima=ultima)

    def _sumar(self, f, inicio):
        with open(f, "rb") as a:
            a.seek(self.leido.get(f, 0))
            for linea in a:
                if not linea.endswith(b"\n"):
                    break  # todavía se está escribiendo
                self.leido[f] = self.leido.get(f, 0) + len(linea)
                if b'"usage"' not in linea:
                    continue
                try:
                    o = json.loads(linea)
                    m = o["message"]
                    u = m["usage"]
                    if datetime.fromisoformat(o["timestamp"]).timestamp() < inicio:
                        continue
                    entrada = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                                          "cache_read_input_tokens"))
                    self.usos[m["id"]] = (entrada, u.get("output_tokens") or 0)  # un mensaje ocupa varias líneas
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue


def leer_codex():
    """Límites de 5 horas y semanal que Codex anotó en su última respuesta."""
    archivos = sorted(((modificado(f), f) for f in CODEX.glob("*/*/*/rollout-*.jsonl")), reverse=True)
    d = dict(limites=[], ultima=archivos[0][0] if archivos else 0, medido=0)
    d["activas"] = sum(time.time() - m < ACTIVA for m, _ in archivos)
    for _, f in archivos[:5]:
        with open(f, "rb") as a:
            a.seek(max(0, os.path.getsize(f) - 4_000_000))
            lineas = [x for x in a.read().split(b"\n") if b'"rate_limits"' in x]
        for linea in reversed(lineas):
            try:
                o = json.loads(linea)
                r = o["payload"]["rate_limits"]
                for k in ("primary", "secondary"):
                    v = r.get(k)
                    if v:
                        h = v["window_minutes"] / 60
                        nombre = "Sem." if h == 168 else f"{h:.0f} h" if h < 48 else t("{} días").format(f"{h / 24:.0f}")
                        d["limites"].append((nombre, v["used_percent"], v["resets_at"]))
                if d["limites"]:
                    d["medido"] = datetime.fromisoformat(o["timestamp"]).timestamp()
                    return d
            except (ValueError, KeyError, TypeError, AttributeError):
                d["limites"] = []
    return d


class SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):  # una redirección se llevaría la clave a otro lado
        return None


def momento(iso):
    return datetime.fromisoformat(iso).timestamp() if iso else None


class CuotaClaude:
    """Límites de la cuenta. Consulta cada 3 minutos y espera más si el servicio lo pide."""

    def __init__(self):
        self.web = urllib.request.build_opener(SinRedireccion)
        self.ultimo = dict(limites=[], medido=0, motivo=None)
        self.fallas, self.proxima, self.token = 0, 0, None

    def leer(self):
        try:
            sesion = json.loads(CREDENCIAL.read_text()).get("claudeAiOauth") or {}
        except (OSError, ValueError):
            sesion = {}
        token = sesion.get("accessToken")
        if not token:
            self.ultimo = dict(limites=[], medido=0, motivo="cuota: falta iniciar sesión")
            return self.ultimo
        if (sesion.get("expiresAt") or 0) / 1000 < time.time():
            self.ultimo = dict(self.ultimo, motivo="sesión vencida: abrí claude")
            return self.ultimo
        if token != self.token:  # sesión nueva: no hace falta esperar
            self.token, self.proxima, self.fallas = token, 0, 0
        if time.monotonic() < self.proxima:
            return self.ultimo
        pedido = urllib.request.Request(USO_CLAUDE, headers={"Authorization": "Bearer " + token,
                                                             "anthropic-beta": "oauth-2025-04-20"})
        espera = 180
        try:
            with self.web.open(pedido, timeout=15) as r:
                self.ultimo = dict(limites=self.interpretar(json.load(r)), medido=time.time(), motivo=None)
            self.fallas = 0
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            codigo = getattr(e, "code", None)
            self.fallas += 1
            espera = min(900, 60 * 2 ** self.fallas)
            if codigo == 429:
                pide = e.headers.get("Retry-After") or ""
                espera = max(espera, min(3600, int(pide) + 5 if pide.isdigit() else 300))
            motivo = "sesión rechazada: abrí claude" if codigo in (401, 403) else "cuota no disponible"
            self.ultimo = dict(self.ultimo, motivo=motivo)
        self.proxima = time.monotonic() + espera
        return self.ultimo

    @staticmethod
    def interpretar(d):
        filas = []
        for x in d.get("limits") or []:
            nombre = {"session": "5 h", "weekly_all": "Sem."}.get(x.get("kind"))
            if nombre:
                filas.append((nombre, x.get("percent") or 0, momento(x.get("resets_at"))))
        if not filas:
            for clave, nombre in (("five_hour", "5 h"), ("seven_day", "Sem.")):
                x = d.get(clave)
                if x:
                    filas.append((nombre, x.get("utilization") or 0, momento(x.get("resets_at"))))
        return filas


def antigravity_viva(pid):
    try:
        return "antigravity" in (psutil.Process(pid).exe() or "").lower()
    except (psutil.Error, ValueError, TypeError):
        return False


class CuotaAntigravity:
    """Pregunta al servidor local de la app, que solo existe mientras está abierta."""

    def __init__(self):
        sin_proxy = urllib.request.ProxyHandler({})
        # su certificado es propio; se acepta porque la dirección siempre es esta misma PC
        propio = urllib.request.HTTPSHandler(context=ssl._create_unverified_context())
        self.web = urllib.request.build_opener(sin_proxy, propio, SinRedireccion)
        self.ultimo = dict(limites=[], medido=0)

    def leer(self):
        for f in sorted(DEMONIO.glob("*.json"), key=modificado, reverse=True):
            try:
                o = json.loads(f.read_text())
                if not antigravity_viva(o.get("pid")):
                    continue
                for esquema, puerto in (("http", o.get("httpPort")), ("https", o.get("httpsPort"))):
                    if puerto:
                        filas = self._pedir(f"{esquema}://127.0.0.1:{int(puerto)}", o["csrfToken"])
                        if filas:
                            self.ultimo = dict(limites=filas, medido=time.time())
                            return self.ultimo
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                continue
        return self.ultimo

    def _pedir(self, base, clave):
        pedido = urllib.request.Request(
            base + "/exa.language_server_pb.LanguageServerService/RetrieveUserQuotaSummary", data=b"{}",
            headers={"X-Codeium-Csrf-Token": clave, "Connect-Protocol-Version": "1", "Content-Type": "application/json"})
        with self.web.open(pedido, timeout=4) as r:
            d = json.load(r)
        filas = []
        for grupo in (d.get("response") or d).get("groups") or []:
            nombre = grupo.get("displayName") or grupo.get("name") or ""
            nombre = "Gemini" if "gemini" in nombre.lower() else "Claude" if "claude" in nombre.lower() else nombre[:8]
            plazos = {}
            for b in grupo.get("buckets") or []:
                resto = (b.get("remaining") or {}).get("remainingFraction", b.get("remainingFraction"))
                if b.get("disabled") or resto is None:
                    continue
                cual = (b.get("window") or "") + (b.get("bucketId") or "")
                plazo = "5 h" if "5h" in cual else "Sem." if "weekly" in cual else None
                if plazo:
                    plazos[plazo] = (100 * (1 - resto), momento(b.get("resetTime")))
            if plazos:
                filas.append((nombre, plazos))
        return filas


def leer_antigravity():
    abierta = any("/antigravity" in (p.info["exe"] or "").lower() for p in psutil.process_iter(["exe"]))
    ultima = max((modificado(f) for f in ANTIGRAVITY.glob("*")), default=0)
    return dict(abierta=abierta, ultima=ultima)


class Radiance:
    """Modelo local: cuál está en la GPU y a qué velocidad escribe."""

    def __init__(self):
        self.previo = None
        self.velocidad = 0  # la última medida mientras escribía

    @staticmethod
    def _pedir(ruta):
        with urllib.request.urlopen(RADIANCE + ruta, timeout=2) as r:
            return r.read().decode()

    def leer(self):
        try:
            modelos = json.loads(self._pedir("/v1/models"))["data"]
            m = next((m for m in modelos if m.get("state") == "resident"), None)
            if not m:
                self.previo = None
                return dict(estado="sin modelo cargado")
            total = 0.0
            for linea in self._pedir("/metrics").splitlines():
                if linea.startswith(("radiance:decode_tokens_total ", "radiance:decode_tokens_total{")):
                    total += float(linea.rsplit(" ", 1)[1])
        except (OSError, ValueError, KeyError, TypeError, urllib.error.URLError):
            self.previo = None
            return dict(estado="apagado")
        ahora, vivo = time.monotonic(), 0
        if self.previo and total >= self.previo[1]:
            vivo = (total - self.previo[1]) / max(ahora - self.previo[0], 0.2)
        self.previo = (ahora, total)
        if vivo:
            self.velocidad = vivo
        return dict(estado="escribiendo" if vivo else "listo", modelo=m["id"], contexto=m.get("max_model_len"),
                    velocidad=self.velocidad, total=total)


class Ias:
    """Consulta en segundo plano; datos siempre tiene lo último."""

    def __init__(self):
        self.datos = {}
        claude, radiance = Claude(), Radiance()
        for nombre, leer, cada in (("claude", claude.leer, 10), ("codex", leer_codex, 10),
                                   ("antigravity", leer_antigravity, 10),
                                   ("cuota_claude", CuotaClaude().leer, 20), ("cuota_antigravity", CuotaAntigravity().leer, 20), ("qwen", radiance.leer, 2)):
            threading.Thread(target=self._bucle, args=(nombre, leer, cada), daemon=True).start()

    def _bucle(self, nombre, leer, cada):
        while True:
            try:
                self.datos[nombre] = leer()
            except Exception as e:
                print(f"{nombre}: {e!r}", flush=True)
            time.sleep(cada)
