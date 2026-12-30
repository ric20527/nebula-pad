"""Temporizador Pomodoro interactivo para el Nebula Pad."""
import time


class Pomodoro:
    def __init__(self, cfg=None, avisar=None):
        self.trabajo = 25
        self.descanso = 5
        self.largo = 15
        self.avisar = avisar
        self.fase = "trabajo"  # trabajo | descanso | largo
        self.ciclo = 1
        self.activo = False
        self.terminado = False
        self.total = self.trabajo * 60
        self.restante = float(self.total)
        self._marca = time.monotonic()
        if cfg:
            self.configurar(cfg)

    def configurar(self, cfg):
        if not isinstance(cfg, dict):
            return
        antes = (self.trabajo, self.descanso, self.largo)
        self.trabajo = int(cfg.get("trabajo", self.trabajo))
        self.descanso = int(cfg.get("descanso", self.descanso))
        self.largo = int(cfg.get("largo", self.largo))
        if (self.trabajo, self.descanso, self.largo) != antes and not self.activo:
            self.reiniciar()

    def _duracion(self, fase):
        return {"trabajo": self.trabajo, "descanso": self.descanso, "largo": self.largo}[fase] * 60

    def _actualizar(self):
        if not self.activo:
            return
        ahora = time.monotonic()
        self.restante = max(0.0, self.restante - (ahora - self._marca))
        self._marca = ahora
        if self.restante <= 0:
            self.activo = False
            self.terminado = True
            fase_fin = self.fase
            if self.avisar:
                self.avisar(fase_fin)
            # Deja lista la fase siguiente
            self._avanzar(activar=False)

    def _avanzar(self, activar=False):
        if self.fase == "trabajo":
            self.fase = "largo" if self.ciclo % 4 == 0 else "descanso"
        else:
            if self.fase == "largo":
                self.ciclo = 1
            else:
                self.ciclo += 1
            self.fase = "trabajo"
        self.total = self._duracion(self.fase)
        self.restante = float(self.total)
        self.activo = activar
        self._marca = time.monotonic()

    def alternar(self):
        self._actualizar()
        self.terminado = False
        if self.restante <= 0:
            self.restante = float(self.total)
        self.activo = not self.activo
        self._marca = time.monotonic()

    def reiniciar(self):
        self.activo = False
        self.terminado = False
        self.total = self._duracion(self.fase)
        self.restante = float(self.total)
        self._marca = time.monotonic()

    def siguiente(self):
        self.terminado = False
        self._avanzar(activar=False)

    def preset(self, minutos):
        self.activo = False
        self.terminado = False
        self.fase = "trabajo"
        self.total = int(minutos) * 60
        self.restante = float(self.total)
        self._marca = time.monotonic()

    def ver(self):
        self._actualizar()
        return dict(fase=self.fase, restante=self.restante, total=self.total,
                    activo=self.activo, ciclo=self.ciclo, terminado=self.terminado)
