"""Shared building blocks for every effect in the rack."""
import uuid

import numpy as np

SR = 48000          # the whole rack runs at 48 kHz (RNNoise requires it)
BLOCK = 480         # 10 ms blocks; every effect receives exactly this many samples
CHUNK = 32          # control-rate step for dynamics (0.67 ms)


def db_to_lin(db):
    return 10.0 ** (np.asarray(db) / 20.0)


def lin_to_db(x):
    return 20.0 * np.log10(np.maximum(np.asarray(x), 1e-9))


def time_coef(ms, step=CHUNK):
    """One-pole smoothing coefficient for a time constant in ms at control rate."""
    return float(np.exp(-step / (SR * max(ms, 0.01) / 1000.0)))


def ramp_gain(prev_db, chunk_db):
    """Expand per-chunk gains (dB) into a smooth per-sample linear gain curve."""
    pts = np.concatenate(([prev_db], chunk_db))
    lin = db_to_lin(pts)
    n = len(chunk_db)
    t = np.arange(1, CHUNK + 1, dtype=np.float32) / CHUNK
    start = lin[:-1, None]
    end = lin[1:, None]
    return (start + (end - start) * t).reshape(n * CHUNK).astype(np.float32)


class Param:
    def __init__(self, key, label, lo, hi, default, unit="", step=None, log=False, choices=None):
        self.key, self.label, self.lo, self.hi = key, label, lo, hi
        self.default, self.unit, self.step, self.log = default, unit, step, log
        self.choices = choices

    def clamp(self, v):
        if self.choices:
            return v if v in self.choices else self.default
        if isinstance(self.default, bool):
            return bool(v)
        return float(min(max(float(v), self.lo), self.hi))

    def describe(self):
        return {k: getattr(self, k) for k in
                ("key", "label", "lo", "hi", "default", "unit", "step", "log", "choices")}


class Effect:
    kind = "effect"
    name = "Effect"
    blurb = ""
    params: list = []
    presets: dict = {}

    def __init__(self, values=None):
        self.id = uuid.uuid4().hex[:8]
        self.enabled = True
        self.preset = None
        self.values = {p.key: p.default for p in self.params}
        if values:
            for k, v in values.items():
                self._assign(k, v)
        self.reset()
        self.update()

    def _assign(self, key, value):
        for p in self.params:
            if p.key == key:
                self.values[key] = p.clamp(value)
                return True
        return False

    def set(self, key, value):
        if self._assign(key, value):
            self.preset = None
            self.update()

    def apply_preset(self, name):
        preset = self.presets.get(name)
        if preset is None:
            return
        for k, v in preset.items():
            self._assign(k, v)
        self.preset = name
        self.update()

    # Subclasses override these.
    def reset(self):
        pass

    def update(self):
        pass

    def process(self, x):
        return x

    def meters(self):
        return {}

    @property
    def latency(self):
        return 0

    def describe(self):
        return {
            "id": self.id, "kind": self.kind, "name": self.name, "blurb": self.blurb,
            "enabled": self.enabled, "values": dict(self.values), "preset": self.preset,
            "params": [p.describe() for p in self.params],
            "presets": list(self.presets.keys()),
        }

    def state(self):
        return {"kind": self.kind, "enabled": self.enabled, "values": dict(self.values),
                "preset": self.preset}
