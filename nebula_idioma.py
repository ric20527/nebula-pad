"""Idioma de las pantallas. En el código los textos están en español; t() da el que corresponde.

Se traduce recién al dibujar: por dentro, los estados se comparan siempre en español.
"""
import os

IDIOMAS = {"en": "English", "es": "Español"}
DIAS = "lunes martes miércoles jueves viernes sábado domingo".split()
MESES = ("enero febrero marzo abril mayo junio julio agosto setiembre "
         "octubre noviembre diciembre").split()
FECHA = "{0} {1} de {2}"  # día de la semana, número, mes

INGLES = {
    # fechas
    **dict(zip(DIAS, "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split())),
    **dict(zip(MESES, "January February March April May June July August September October November December".split())),
    FECHA: "{0}, {2} {1}",
    # rótulo y nombres de las pantallas
    "Computadora": "Computer", "Mis IAs": "My AIs", "Impresoras": "Printers", "Programas": "Programs", "Reloj": "Clock",
    "Música": "Music", "Botones": "Buttons", "Pomodoro": "Pomodoro", "Juego": "Game", "lámina {} de {}": "sheet {} of {}", "página {} de {}": "page {} of {}",
    # computadora y programas
    "Disco": "Disk", "Sistema": "System", "Red": "Net", "baja {}": "down {}", "sube {}": "up {}", "Uso": "Usage",
    "{} GB libres": "{} GB free", "Procesador": "Processor", "Memoria": "Memory", "Consumo": "Power", "Ventil.": "Fan",
    "Próximos eventos": "Upcoming events", "Sin eventos": "No events",
    # reloj y clima
    "sin datos": "no data", "mín {}°   máx {}°": "low {}°   high {}°", "lluvia {}%": "rain {}%", "sin datos del clima": "no weather data",
    "encendida {}": "up {}", "buscando la hora": "getting the time", "PC sin conectar": "PC not connected", "sin WiFi": "no WiFi",
    "Encender PC": "Wake PC", "Encendiendo PC…": "Waking PC…", "Pronóstico": "Forecast", "Hoy": "Today", "Mañana": "Tomorrow",
    "Próximas horas": "Next hours", "tocá para volver": "tap to go back", "próx. {}": "next {}", "ahora: {}": "now: {}",
    "despejado": "clear", "casi despejado": "mostly clear", "algo nublado": "partly cloudy", "nublado": "cloudy", "niebla": "fog",
    "llovizna": "drizzle", "llovizna helada": "freezing drizzle", "lluvia débil": "light rain", "lluvia": "rain", "lluvia fuerte": "heavy rain",
    "lluvia helada": "freezing rain", "nieve": "snow", "nieve fuerte": "heavy snow", "chaparrones": "showers",
    "chaparrones fuertes": "heavy showers", "tormenta": "thunderstorm", "tormenta y granizo": "storm with hail",
    # IAs
    "sin actividad": "no activity", "recién": "just now", "hace {}": "{} ago", "en pausa": "paused", "trabajando": "working", "{} trabajando": "{} working",
    "renovado": "just reset", "renueva en {}": "resets in {}", "leyendo": "reading", "{} escritos hoy, dato {}": "{} written today, {}",
    "escritos hoy": "written today", "{} leídos": "{} read", "dato {}": "updated {}", "sin datos de uso": "no usage data",
    "abierta": "open", "cerrada": "closed", "Sem.": "Week", "Sem": "Wk", "{} días": "{} days", "Última actividad": "Last activity",
    "{} escritos desde que cargó": "{} written since loaded", "cuota: falta iniciar sesión": "quota: sign in needed",
    "sesión vencida: abrí claude": "session expired: open claude", "sesión rechazada: abrí claude": "session rejected: open claude",
    "cuota no disponible": "quota unavailable", "sin modelo cargado": "no model loaded", "apagado": "off", "escribiendo": "writing", "listo": "ready",
    # impresoras
    "Falta conectar las impresoras": "No printers connected yet", "En la PC: python3 nebula_impresoras.py": "On the PC: python3 nebula_impresoras.py",
    "Sin impresión": "Nothing printing", "{}%, faltan {}": "{}%, {} left", "faltan {}": "{} left", "{}, termina {}": "{}, ends {}",
    "capa {} de {}": "layer {} of {}", "boquilla {}°   cama {}°": "nozzle {}°   bed {}°",
    "nivelando la cama": "leveling the bed", "calentando la cama": "heating the bed", "cambiando filamento": "changing filament",
    "sin filamento": "out of filament", "calentando la boquilla": "heating the nozzle", "calibrando": "calibrating",
    "revisando la cama": "checking the bed", "revisando la 1.ª capa": "checking 1st layer", "buscando el inicio": "homing",
    "limpiando la boquilla": "cleaning the nozzle", "libre": "idle", "iniciando": "starting", "preparando": "preparing", "imprimiendo": "printing",
    "terminó": "finished", "falló": "failed", "cancelada": "canceled", "detenida": "stopped", "conectando": "connecting",
    "no responde": "not responding", "apagada o sin red": "off or no network", "código rechazado": "code rejected",
    "no es la misma impresora": "not the same printer", "se cortó la conexión": "connection lost", "respuesta desconocida": "unknown response",
    "Luz": "Light", "Cámara": "Camera", "Pieza": "Model", "Seguir": "Resume", "¿Confirmar?": "Confirm?",
    "Conectando cámara…": "Connecting camera…", "Cámara no disponible": "Camera unavailable", "Volver": "Back",
    # juego
    "No hay ningún juego abierto": "No game is running", "en pausa o cargando": "paused or loading", "1% más lento {}": "1% low {}",
    "{} de {} GB": "{} of {} GB", "jugando {}": "playing {}",
    # música
    "Sin título": "Untitled", "{}, en pausa": "{}, paused", "No hay nada sonando": "Nothing is playing", "Poné música o un video en la PC": "Play music or a video on the PC",
    "Mic. mudo": "Mic muted", "Mic. activo": "Mic on", "Salida": "Output", "Reproductor": "Player",
    # botones
    "Abrir en la PC": "Open on the PC", "seguir": "next", "volver": "back", "abriendo": "opening", "no se pudo abrir": "couldn't open",
    "ejecutando": "running", "listo!": "done!", "falló": "failed", "enviado": "sent",
    "Micrófono": "Microphone", "Audio": "Audio", "Bloquear": "Lock", "Suspender": "Suspend", "Captura": "Screenshot",
    "No molestar": "Do not disturb", "Tema PC": "PC theme", "activo": "on", "mudo": "muted", "oscuro": "dark", "claro": "light",
    "hoja {} de {}": "page {} of {}",
    # pomodoro
    "Trabajo": "Focus", "Descanso": "Break", "Descanso largo": "Long break", "Iniciar": "Start", "Pausar": "Pause",
    "Reiniciar": "Reset", "Siguiente": "Skip", "ciclo {}": "cycle {}", "en marcha": "running", "terminado": "finished",
    "Pomodoro terminado": "Pomodoro finished", "Hora de descansar": "Time for a break", "Hora de volver al trabajo": "Back to focus",
    # avisos
    "Fijate en la impresora": "Check the printer", "Respondé en la PC": "Answer on the PC", "{} te pregunta algo": "{} has a question", "{} pide permiso": "{} needs permission",
    "está en pausa": "is paused", "tiene un error": "has an error", "Código {}": "Code {}", "Pide acceso": "Access request", "Acceso a: {}": "Access to: {}",
    "{}  (1 de {})": "{}  (1 of {})", "… sigue en la PC": "… more on the PC", "tocá la pantalla para cerrar": "tap the screen to close",
    "Aviso": "Notice", "Notificación": "Notification", "Calendario": "Calendar", "Empieza en {}": "Starts in {}", "Reunión de ejemplo": "Sample meeting",
    # app: colores y formatos
    "Plano azul": "Blueprint", "Noche": "Night", "Grafito": "Graphite", "Bosque": "Forest", "Fósforo": "Phosphor", "Vino": "Wine", "Atardecer": "Sunset",
    "Blanco y negro": "Black and white", "Laboratorio": "Laboratory", "Colores vivos": "Vivid colors", "Papel": "Paper",
    "Ámbar CRT": "Amber CRT", "Ártico": "Arctic", "Ciberpunk": "Cyberpunk", "Océano": "Ocean", "Arena": "Sand",
    "Plano técnico": "Technical drawing", "Papel milimetrado, cotas y barras rayadas": "Graph paper, dimension lines and hatched bars",
    "Tarjetas": "Cards", "Bloques redondeados y barras llenas": "Rounded blocks and solid bars",
    "Minimalista": "Minimalist", "Sin marcos, números grandes y líneas finas": "No frames, big numbers and thin lines",
    "Consola": "Console", "Letra de terminal y barras de bloques": "Terminal lettering and block bars",
    "Neón": "Neon", "Trazos que brillan sobre fondo oscuro": "Glowing strokes on a dark background",
    "Relojes de aguja y reglas graduadas": "Needle gauges and graduated scales",
    "Bloques de color": "Color blocks", "Colores plenos y números enormes": "Solid colors and huge numbers",
    "Cabina HUD": "Cockpit HUD", "Miras en las esquinas y diales tácticos": "Corner reticles and tactical dials",
    "VFD Retro": "Retro VFD", "Vúmetros de LEDs y barras escalonadas": "LED meters and stepped bars",
    "Editorial": "Editorial", "Estilo impreso suizo con filetes dobles": "Swiss print style with double rules",
    "Cristal": "Glass", "Tarjetas suaves, brillo sutil y píldoras": "Soft cards, subtle glow and pills",
    "Tablero": "Dashboard", "Tacómetros deportivos con zona roja": "Sport tachometers with redline",
    # app: datos de ejemplo
    "Datos": "Data", "Canción de ejemplo": "Sample song", "Artista": "Artist", "Impresora {}": "Printer {}", "Engranaje": "Gear", "Juego de ejemplo": "Sample game",
}


def de_la_pc():
    """El idioma de la PC: español, o inglés para todos los demás."""
    v = next((v for v in map(os.environ.get, ("LC_ALL", "LC_MESSAGES", "LANG")) if v), "es")
    return "es" if v.startswith("es") else "en"


_actual = "es"


def usar(idioma):
    global _actual
    _actual = idioma


def textos(idioma):
    """Las traducciones que hacen falta para ese idioma; también viajan al Pad."""
    return INGLES if idioma == "en" else {}


def t(texto):
    return textos(_actual).get(texto, texto)


def fecha_larga(semana, dia, mes):
    """Semana desde 0 (lunes) y mes desde 1."""
    return t(FECHA).format(t(DIAS[semana]), dia, t(MESES[mes - 1]))


def dia_corto(semana):
    return t(DIAS[semana])[:3]


def fecha_corta(f):
    if _actual == "en":
        return f"{dia_corto(f.weekday())}, {t(MESES[f.month - 1])[:3]} {f.day}, {f.year}"
    return f"{dia_corto(f.weekday())} {f.day} · {f.month} · {f.year}"
