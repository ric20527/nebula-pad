#!/usr/bin/env python3
"""Conecta tus impresoras Bambu Lab al panel.

  python3 nebula_impresoras.py          busca las impresoras y pide el código de cada una
  python3 nebula_impresoras.py quitar   borra los códigos guardados

El código de acceso está en la pantalla de la impresora, en Ajustes > Solo LAN. Solo hay que
mirarlo: no actives ese modo. Queda guardado en esta PC, en un archivo que solo lee tu usuario.
"""
import getpass, hashlib, json, os, select, socket, struct, subprocess, sys, time

import nebula_bambu as nb


def buscar(espera=40):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    s.bind(("", 2021))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack("4sl", socket.inet_aton("239.255.255.250"), socket.INADDR_ANY))
    vistas, fin = {}, time.monotonic() + espera
    while time.monotonic() < fin and len(vistas) < 2:
        if not select.select([s], [], [], 1)[0]:
            continue
        datos, (ip, _) = s.recvfrom(4096)
        campos = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in datos.decode(errors="replace").splitlines())}
        if "bambulab" in campos.get("nt", "") and campos.get("usn"):
            vistas[campos["usn"]] = dict(nombre=(campos.get("devname.bambu.com") or "Impresora")[:16], ip=ip, serie=campos["usn"])
    return sorted(vistas.values(), key=lambda v: v["nombre"])


def guardar(lista):
    nb.CONFIG.parent.mkdir(parents=True, exist_ok=True)
    nuevo = nb.CONFIG.with_suffix(".nuevo")
    nuevo.unlink(missing_ok=True)
    with os.fdopen(os.open(nuevo, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
        json.dump(lista, f, indent=2, ensure_ascii=False)
    os.replace(nuevo, nb.CONFIG)


def reiniciar_panel():
    if subprocess.run(["systemctl", "--user", "is-enabled", "-q", "nebula-panel"], stderr=subprocess.DEVNULL).returncode == 0:
        subprocess.run(["systemctl", "--user", "restart", "nebula-panel"])
        print("El panel se reinició para tomar el cambio.")


def probar(v):
    """Lee el estado una vez. Devuelve None si anduvo, o el motivo."""
    try:
        m = nb.Mqtt(v["ip"], v["huella"], v["serie"], v["codigo"], v.get("puerto", nb.PUERTO_ESTADO))
    except nb.Rechazado as e:
        return str(e)
    except OSError as e:
        return f"no pude conectarme ({e})"
    try:
        fin = time.monotonic() + 15
        while time.monotonic() < fin:
            if (m.informe(2) or {}).get("gcode_state"):
                return None
        return "aceptó el código, pero no informa su estado"
    except OSError:
        return "aceptó el código, pero cortó la conexión"
    finally:
        m.cerrar()


def main():
    if sys.argv[1:] == ["quitar"]:
        nb.CONFIG.unlink(missing_ok=True)
        print("Códigos borrados.")
        return reiniciar_panel()
    if sys.argv[1:]:
        raise SystemExit(__doc__)
    print("Buscando impresoras en tu red (hasta 40 segundos)...")
    encontradas = buscar()
    if not encontradas:
        raise SystemExit("No encontré ninguna. Fijate que estén prendidas y en la misma red.")
    try:
        lista = json.loads(nb.CONFIG.read_text())
    except (OSError, ValueError):
        lista = []
    print("El código son 8 caracteres: Ajustes > Solo LAN, en la pantalla de la impresora.")
    print("Solo miralo, no actives ese modo. Al escribirlo acá no se ve nada: es normal.\n")
    cambios = False
    for v in encontradas:
        try:
            with nb.conectar(v["ip"], nb.PUERTO_ESTADO) as s:
                cert = s.getpeercert(True)
        except OSError:
            print(f"{v['nombre']}: no acepta la conexión, la salteo.")
            continue
        if v["serie"].encode() not in cert:
            print(f"{v['nombre']}: su certificado no coincide con su número de serie; por seguridad la salteo.")
            continue
        v["huella"] = hashlib.sha256(cert).hexdigest()
        for _ in range(3):
            v["codigo"] = getpass.getpass(f"Código de {v['nombre']} ({v['ip']}), o Enter para saltearla: ").strip()
            if not v["codigo"]:
                break
            falla = probar(v)
            if not falla:
                print(f"  {v['nombre']}: conectada.")
                lista = [x for x in lista if x["serie"] != v["serie"]] + [v]
                cambios = True
                break
            print(f"  {v['nombre']}: {falla}.")
    if cambios:
        guardar(sorted(lista, key=lambda x: x["nombre"]))
        reiniciar_panel()
    else:
        print("No cambié nada.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado; no guardé nada.")
