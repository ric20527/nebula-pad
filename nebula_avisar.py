#!/usr/bin/env python3
"""Muestra un aviso en el Nebula Pad desde la terminal o cualquier script.

  python3 nebula_avisar.py "Compilación lista"
  python3 nebula_avisar.py "Backup terminado" "Se guardaron 4,2 GB sin errores" --tiempo 60
  python3 nebula_avisar.py "Atención" "Disco casi lleno" --tono ambar
"""
import argparse, sys

from nebula_permisos import enviar_mensaje


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("titulo", help="Título del aviso")
    ap.add_argument("texto", nargs="?", default="", help="Texto o detalle opcional")
    ap.add_argument("--tiempo", type=int, default=30, help="Segundos en pantalla (5 a 600)")
    ap.add_argument("--tono", choices=("acento", "ambar", "rojo"), default="acento", help="Color del encabezado")
    ap.add_argument("--origen", default="", help="Nombre del programa o script")
    a = ap.parse_args()
    ok = enviar_mensaje(dict(tipo="aviso", titulo=a.titulo, texto=a.texto, dura=a.tiempo, tono=a.tono, origen=a.origen))
    if not ok:
        print("No se encontró el panel Nebula corriendo en esta PC.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
