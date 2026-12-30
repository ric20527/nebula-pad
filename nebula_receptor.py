"""Corre en el Nebula Pad: recibe cuadros por stdin, los muestra y avisa los toques.

Por cada toque escribe una "T" en stdout.
Pausa la interfaz de Creality mientras hay cuadros y la restaura al terminar,
al cortarse la conexión o si pasan ESPERA segundos sin recibir nada.
"""
import fcntl, mmap, os, select, signal, struct, subprocess, time, zlib

ESPERA = 15
CUADRO = 480 * 272 * 4
EVENTO = struct.Struct("llHHi")
EVIOCGRAB = 0x80044590  # valor para MIPS; en x86/ARM es 0x40044590
ultimo_toque = 0


def pid(nombre):
    return int(subprocess.check_output(["pidof", nombre]).split()[0])


def salir(*_):
    raise SystemExit(0)


def toques(tactil):
    """Lee los eventos pendientes; ignora rebotes de menos de 0,3 s."""
    global ultimo_toque
    try:
        datos = os.read(tactil, EVENTO.size * 64)
    except BlockingIOError:
        return
    for _, _, tipo, codigo, valor in EVENTO.iter_unpack(datos):
        if (tipo, codigo, valor) == (1, 330, 1):  # BTN_TOUCH apretado
            ahora = time.monotonic()
            if ahora - ultimo_toque > 0.3:
                os.write(1, b"T\n")
            ultimo_toque = ahora


def leer(n, tactil):
    datos = b""
    limite = time.monotonic() + ESPERA
    while len(datos) < n:
        listos = select.select([0, tactil], [], [], max(0, limite - time.monotonic()))[0]
        if tactil in listos:
            toques(tactil)
        if 0 not in listos:
            if time.monotonic() >= limite:
                return None
            continue
        limite = time.monotonic() + ESPERA
        parte = os.read(0, min(65536, n - len(datos)))
        if not parte:
            return None
        datos += parte
    return datos


def main():
    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(s, salir)
    candado = open("/tmp/nebula_receptor.lock", "w")
    for _ in range(ESPERA + 5):  # espera a que un receptor anterior termine
        try:
            fcntl.flock(candado, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            time.sleep(1)
    else:
        raise SystemExit("ya hay otro receptor activo")

    fb = os.open("/dev/fb0", os.O_RDWR)
    fijo = bytearray(80)
    fcntl.ioctl(fb, 0x4602, fijo)
    largo = struct.unpack_from("I", fijo, 20)[0]
    if struct.unpack_from("I", fijo, 44)[0] != 1920 or largo < CUADRO:
        raise SystemExit("formato de pantalla inesperado")
    mem = mmap.mmap(fb, largo, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
    tactil = os.open("/dev/input/event0", os.O_RDONLY | os.O_NONBLOCK)
    monitor, interfaz = pid("Monitor"), pid("display-server")
    previo = None
    try:
        while True:
            cab = leer(4, tactil)
            datos = cab and leer(struct.unpack("!I", cab)[0], tactil)
            if not datos:
                break
            cuadro = zlib.decompress(datos)
            if len(cuadro) != CUADRO:
                break
            if previo is None:
                os.kill(monitor, signal.SIGSTOP)
                os.kill(interfaz, signal.SIGSTOP)
                previo = mem[:]
                # exclusivo: la interfaz de Creality no recibe estos toques al volver
                fcntl.ioctl(tactil, EVIOCGRAB, 1)
            for i in range(largo // CUADRO):
                mem[i * CUADRO:(i + 1) * CUADRO] = cuadro
    finally:
        if previo is not None:
            mem[:] = previo
        os.close(tactil)  # también libera el táctil
        os.kill(interfaz, signal.SIGCONT)
        os.kill(monitor, signal.SIGCONT)


main()
