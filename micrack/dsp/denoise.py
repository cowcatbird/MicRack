"""Background noise removal using RNNoise (Xiph, BSD licence)."""
import ctypes
import os

import numpy as np

from .base import BLOCK, Effect, Param, time_coef

_DLL = os.path.join(os.path.dirname(os.path.dirname(__file__)), "bin", "rnnoise.dll")
_lib = None


def _load():
    global _lib
    if _lib is None:
        lib = ctypes.CDLL(_DLL)
        lib.rnnoise_create.argtypes = [ctypes.c_void_p]
        lib.rnnoise_create.restype = ctypes.c_void_p
        lib.rnnoise_destroy.argtypes = [ctypes.c_void_p]
        lib.rnnoise_process_frame.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_float),
                                              ctypes.POINTER(ctypes.c_float)]
        lib.rnnoise_process_frame.restype = ctypes.c_float
        _lib = lib
    return _lib


class NoiseRemover(Effect):
    kind = "denoise"
    name = "Noise Remover"
    blurb = "AI noise removal: fans, traffic, keyboards and hum fade away, speech stays."
    params = [
        Param("strength", "Strength", 0, 100, 100.0, "%", step=1),
        Param("voice_gate", "Voice gate", 0, 95, 0.0, "%", step=1),
    ]
    presets = {
        "Light": {"strength": 60, "voice_gate": 0},
        "Full": {"strength": 100, "voice_gate": 0},
        "Full + voice gate": {"strength": 100, "voice_gate": 60},
    }
    DELAY = 960  # RNNoise output lags its input by two frames

    def reset(self):
        lib = _load()
        if getattr(self, "state_ptr", None):
            lib.rnnoise_destroy(self.state_ptr)
        self.state_ptr = lib.rnnoise_create(None)
        self.buf = np.zeros(BLOCK, dtype=np.float32)
        self.dry = np.zeros(self.DELAY, dtype=np.float32)
        self.prob = 0.0
        self.gate = 1.0
        self.removed = 0.0

    def __del__(self):
        if getattr(self, "state_ptr", None) and _lib is not None:
            _lib.rnnoise_destroy(self.state_ptr)
            self.state_ptr = None

    def process(self, x):
        v = self.values
        np.multiply(x, 32768.0, out=self.buf)
        ptr = self.buf.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
        self.prob = float(_lib.rnnoise_process_frame(self.state_ptr, ptr, ptr))
        wet = self.buf / 32768.0

        line = np.concatenate((self.dry, x))
        dry, self.dry = line[: len(x)], line[len(x):]
        s = v["strength"] / 100.0
        y = s * wet + (1 - s) * dry

        if v["voice_gate"] > 0:
            want = 1.0 if self.prob * 100 >= v["voice_gate"] else 0.03
            coef = time_coef(5 if want > self.gate else 120, step=len(x))
            new = coef * self.gate + (1 - coef) * want
            y = y * np.linspace(self.gate, new, len(x), dtype=np.float32)
            self.gate = new

        e_in = float(np.sum(dry ** 2)) + 1e-12
        e_out = float(np.sum(y ** 2)) + 1e-12
        self.removed = 0.9 * self.removed + 0.1 * min(0.0, 10 * float(np.log10(e_out / e_in)))
        return y.astype(np.float32)

    def meters(self):
        return {"voice": self.prob, "gr": self.removed}

    @property
    def latency(self):
        return self.DELAY
