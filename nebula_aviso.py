#!/usr/bin/env python3
"""Hook PermissionRequest de Claude Code y Codex: avisa en el Nebula Pad.

Solo avisa. Nunca imprime nada, así que no puede aprobar ni rechazar: eso se hace en la PC.
Termina enseguida para no demorar la pregunta en la PC.
"""
import json, os, socket, sys

try:
    pedido = json.load(sys.stdin)
    if pedido.get("hook_event_name") == "PermissionRequest":
        pedido["ia"] = "Codex" if sys.argv[1:] == ["codex"] else "Claude"
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(2)
        s.connect(os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "nebula-avisos.sock"))
        s.sendall(json.dumps(pedido).encode() + b"\n")
except Exception:
    pass
