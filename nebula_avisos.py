#!/usr/bin/env python3
"""Activa o quita los avisos de Claude Code y Codex en el Nebula Pad (solo avisan, no aprueban).

  python3 nebula_avisos.py activar
  python3 nebula_avisos.py quitar
  python3 nebula_avisos.py estado

Agrega un hook PermissionRequest a ~/.claude/settings.json y ~/.codex/hooks.json, sin
tocar lo demás y con una copia de cada archivo al lado (.antes-nebula).
"""
import json, os, shlex, shutil, sys
from pathlib import Path

CASA = Path.home()
GUION = CASA / ".local/share/nebula/nebula_aviso.py"
ARCHIVOS = (("claude", CASA / ".claude/settings.json"), ("codex", CASA / ".codex/hooks.json"))


def abrir(ruta):
    try:
        d = json.loads(ruta.read_text()) if ruta.exists() and ruta.read_text().strip() else {}
    except ValueError:
        raise SystemExit(f"{ruta} no es un JSON válido; no cambio nada.")
    if not isinstance(d, dict) or not isinstance(d.get("hooks", {}), dict):
        raise SystemExit(f"{ruta} tiene un formato que no conozco; no lo toco.")
    return d


def nuestro(h):
    return "nebula_aviso.py" in str(h.get("command", ""))


def sin_nuestros(d):
    grupos = []
    for g in d.get("hooks", {}).get("PermissionRequest", []):
        quedan = [h for h in g.get("hooks", []) if not nuestro(h)]
        if quedan or not g.get("hooks"):
            grupos.append({**g, "hooks": quedan} if "hooks" in g else g)
    d.setdefault("hooks", {})["PermissionRequest"] = grupos
    if not grupos:
        del d["hooks"]["PermissionRequest"]
    if not d["hooks"]:
        del d["hooks"]


def guardar(ruta, d):
    ruta = ruta.resolve()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    modo = 0o600
    if ruta.exists():
        modo = ruta.stat().st_mode & 0o777
        shutil.copy2(ruta, f"{ruta}.antes-nebula")
    nuevo = ruta.with_name(ruta.name + ".nuevo")
    nuevo.write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
    os.chmod(nuevo, modo)
    os.replace(nuevo, ruta)


def main():
    accion = sys.argv[1] if len(sys.argv) == 2 else ""
    if accion not in ("activar", "quitar", "estado"):
        raise SystemExit(__doc__)
    datos = [(ia, ruta, abrir(ruta)) for ia, ruta in ARCHIVOS]  # si uno está mal, no cambia ninguno
    if accion == "estado":
        for ia, ruta, d in datos:
            si = any(nuestro(h) for g in d.get("hooks", {}).get("PermissionRequest", []) for h in g.get("hooks", []))
            print(f"{ia}: {'activado' if si else 'sin activar'}")
        return
    if accion == "activar":
        GUION.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(Path(__file__).with_name("nebula_aviso.py"), GUION)
    for ia, ruta, d in datos:
        antes = json.dumps(d)
        sin_nuestros(d)
        if accion == "activar":
            orden = f"python3 {shlex.quote(str(GUION))} {ia} 2>/dev/null || true"
            d.setdefault("hooks", {}).setdefault("PermissionRequest", []).append(
                {"hooks": [{"type": "command", "command": orden, "timeout": 75}]})
        if json.dumps(d) != antes:
            guardar(ruta, d)
    if accion == "quitar":
        GUION.unlink(missing_ok=True)
        print("Avisos quitados.")
    else:
        print("Avisos activados. En Codex falta aprobarlo: Configuración › Hooks (o /hooks en la terminal).")


main()
