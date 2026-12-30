"""Lectura unificada de sensores de hardware: GPU (AMD, NVIDIA, Intel), consumo (W), ventiladores y MAC."""
import glob, os, shutil, subprocess, threading, time
from pathlib import Path

import psutil


def _leer_num(ruta):
    try:
        return int(Path(ruta).read_text().strip())
    except (OSError, ValueError):
        return None


def _interfaz_defecto():
    try:
        for linea in Path("/proc/net/route").read_text().splitlines()[1:]:
            c = linea.split()
            if len(c) >= 2 and c[1] == "00000000":
                return c[0]
    except OSError:
        pass
    return None


def detectar_mac():
    """Dirección MAC de la placa de red principal (para Wake-on-LAN), o ''."""
    preferidas = []
    defecto = _interfaz_defecto()
    if defecto:
        preferidas.append(defecto)
    for ruta in sorted(glob.glob("/sys/class/net/*")):
        n = os.path.basename(ruta)
        if n not in preferidas and n != "lo" and not n.startswith(("docker", "br-", "veth", "virbr", "tailscale", "wg", "tun")):
            preferidas.append(n)
    # Priorizar cableada (en*/eth*) para WoL si existe con dirección válida, si no la activa
    ordenadas = sorted(preferidas, key=lambda n: (0 if n.startswith(("en", "eth")) else 1, 0 if n == defecto else 1))
    for n in ordenadas:
        try:
            mac = Path(f"/sys/class/net/{n}/address").read_text().strip().upper()
            if mac and mac != "00:00:00:00:00:00":
                return mac
        except OSError:
            continue
    return ""


class SensoresGPU:
    """Lee uso, VRAM, temperatura, watts y ventilador de AMD, NVIDIA o Intel sin trabar el panel."""

    def __init__(self):
        self.tipo = None
        self._amd_busy = None
        self._amd_vram = []
        self._amd_power = None
        self._amd_power_cap = None
        self._intel_cur = None
        self._intel_max = None
        self._nv_datos = {}
        self._nv_lock = threading.Lock()

        # 1) AMD (amdgpu sysfs)
        rutas = sorted(glob.glob("/sys/class/drm/card*/device/gpu_busy_percent"))
        if rutas:
            self.tipo = "amd"
            self._amd_busy = rutas[0]
            base = os.path.dirname(rutas[0])
            self._amd_vram = [os.path.join(base, "mem_info_vram_" + x) for x in ("used", "total")]
            hw = sorted(glob.glob(os.path.join(base, "hwmon/hwmon*/power1_average"))) or \
                 sorted(glob.glob(os.path.join(base, "hwmon/hwmon*/power1_input")))
            if hw:
                self._amd_power = hw[0]
                cap = os.path.join(os.path.dirname(hw[0]), "power1_cap")
                if os.path.exists(cap):
                    self._amd_power_cap = cap
            return

        # 2) NVIDIA (nvidia-smi en segundo plano)
        if shutil.which("nvidia-smi"):
            self.tipo = "nvidia"
            threading.Thread(target=self._bucle_nvidia, daemon=True).start()
            return

        # 3) Intel (i915 / xe)
        cur = sorted(glob.glob("/sys/class/drm/card*/gt_cur_freq_mhz"))
        mx = sorted(glob.glob("/sys/class/drm/card*/gt_max_freq_mhz"))
        if cur and mx:
            self.tipo = "intel"
            self._intel_cur, self._intel_max = cur[0], mx[0]

    def _bucle_nvidia(self):
        cmd = ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit,fan.speed",
               "--format=csv,noheader,nounits"]
        while True:
            try:
                out = subprocess.check_output(cmd, text=True, timeout=4).strip().splitlines()
                if out:
                    partes = [p.strip() for p in out[0].split(",")]
                    def fl(i):
                        try:
                            return float(partes[i])
                        except (IndexError, ValueError):
                            return None
                    mib = 1024 * 1024
                    u, tot = fl(1), fl(2)
                    d = dict(
                        gpu=fl(0),
                        vram=[int(u * mib), int(tot * mib)] if u is not None and tot else [None, None],
                        gpu_t=fl(3),
                        gpu_w=fl(4),
                        gpu_w_cap=fl(5),
                        nv_fan=fl(6),
                    )
                    with self._nv_lock:
                        self._nv_datos = d
            except (OSError, subprocess.SubprocessError):
                pass
            time.sleep(1.5)

    def leer(self, temps):
        """Devuelve dict con gpu, gpu_t, vram, gpu_w, gpu_w_cap, fan_rpm, fan_pct."""
        def temp(chip):
            return temps[chip][0].current if temps.get(chip) else None

        res = dict(gpu=None, gpu_t=None, vram=[None, None], gpu_w=None, gpu_w_cap=None, fan_rpm=None, fan_pct=None)
        if self.tipo == "amd":
            res["gpu"] = _leer_num(self._amd_busy)
            res["gpu_t"] = temp("amdgpu")
            res["vram"] = [_leer_num(r) for r in self._amd_vram]
            pw = _leer_num(self._amd_power) if self._amd_power else None
            if pw is not None:
                res["gpu_w"] = pw / 1_000_000.0
            cap = _leer_num(self._amd_power_cap) if self._amd_power_cap else None
            if cap:
                res["gpu_w_cap"] = cap / 1_000_000.0
        elif self.tipo == "nvidia":
            with self._nv_lock:
                d = dict(self._nv_datos)
            res["gpu"] = d.get("gpu")
            res["gpu_t"] = d.get("gpu_t")
            res["vram"] = d.get("vram", [None, None])
            res["gpu_w"] = d.get("gpu_w")
            res["gpu_w_cap"] = d.get("gpu_w_cap")
            if d.get("nv_fan") is not None:
                res["fan_pct"] = d["nv_fan"]
        elif self.tipo == "intel":
            cur, mx = _leer_num(self._intel_cur), _leer_num(self._intel_max)
            if cur is not None and mx:
                res["gpu"] = min(100, round(100 * cur / mx))
            res["gpu_t"] = temp("i915") or temp("xe") or temp("iwlwifi_1")

        # Ventiladores del sistema (hwmon / psutil)
        try:
            fans = psutil.sensors_fans() or {}
            rpms = [f.current for lista in fans.values() for f in lista if f.current is not None]
            if rpms:
                res["fan_rpm"] = max(rpms)
                if res["fan_pct"] is None:
                    res["fan_pct"] = min(100.0, res["fan_rpm"] / 30.0)  # escala ~3000 RPM
        except (AttributeError, OSError):
            pass
        return res
