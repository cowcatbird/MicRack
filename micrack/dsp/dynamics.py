"""Compressor, noise gate, de-esser and limiter.

All four run their gain computers at a control rate of one step per CHUNK
samples and interpolate the gain back to audio rate, which keeps them cheap
enough for pure Python while staying click-free.
"""
import numpy as np
from scipy.signal import butter, sosfilt

from .base import CHUNK, SR, Effect, Param, db_to_lin, lin_to_db, ramp_gain, time_coef


def chunk_peaks_db(x):
    return lin_to_db(np.abs(x.reshape(-1, CHUNK)).max(axis=1))


class Compressor(Effect):
    kind = "compressor"
    name = "Compressor"
    blurb = "Evens out loud and quiet moments so your voice sits at a steady level."
    params = [
        Param("threshold", "Threshold", -60, 0, -18.0, "dB", step=0.5),
        Param("ratio", "Ratio", 1, 20, 3.0, ":1", step=0.1, log=True),
        Param("attack", "Attack", 0.1, 100, 5.0, "ms", log=True),
        Param("release", "Release", 10, 1000, 120.0, "ms", log=True),
        Param("makeup", "Makeup", 0, 24, 4.0, "dB", step=0.5),
    ]
    presets = {
        "Gentle": {"threshold": -20, "ratio": 2, "attack": 10, "release": 200, "makeup": 3},
        "Vocal": {"threshold": -18, "ratio": 3, "attack": 5, "release": 120, "makeup": 4},
        "Broadcast": {"threshold": -24, "ratio": 4, "attack": 3, "release": 100, "makeup": 8},
        "Squash": {"threshold": -32, "ratio": 10, "attack": 1, "release": 80, "makeup": 14},
    }
    KNEE = 6.0

    def reset(self):
        self.env = 0.0
        self.last_db = 0.0
        self.gr = 0.0

    def update(self):
        v = self.values
        self.att = time_coef(v["attack"])
        self.rel = time_coef(v["release"])

    def static_curve(self, level):
        v = self.values
        over = level - v["threshold"]
        slope = 1.0 / v["ratio"] - 1.0
        k = self.KNEE
        return np.where(2 * over < -k, 0.0,
                        np.where(2 * np.abs(over) <= k, slope * (over + k / 2) ** 2 / (2 * k),
                                 slope * over))

    def process(self, x):
        target = self.static_curve(chunk_peaks_db(x))
        env, att, rel = self.env, self.att, self.rel
        out = np.empty_like(target)
        for i, t in enumerate(target):
            env = att * env + (1 - att) * t if t < env else rel * env + (1 - rel) * t
            out[i] = env
        self.env = env
        self.gr = float(out.min())
        gains = out + self.values["makeup"]
        y = x * ramp_gain(self.last_db, gains)
        self.last_db = float(gains[-1])
        return y

    def meters(self):
        return {"gr": self.gr}


class NoiseGate(Effect):
    kind = "gate"
    name = "Noise Gate"
    blurb = "Mutes the mic between words so keyboard and room noise stay out."
    params = [
        Param("threshold", "Threshold", -80, 0, -45.0, "dB", step=0.5),
        Param("range", "Reduction", 0, 80, 40.0, "dB", step=1),
        Param("attack", "Attack", 0.1, 50, 1.0, "ms", log=True),
        Param("hold", "Hold", 0, 500, 80.0, "ms"),
        Param("release", "Release", 5, 1000, 150.0, "ms", log=True),
    ]
    presets = {
        "Soft": {"threshold": -50, "range": 15, "attack": 2, "hold": 120, "release": 250},
        "Standard": {"threshold": -45, "range": 40, "attack": 1, "hold": 80, "release": 150},
        "Tight": {"threshold": -38, "range": 70, "attack": 0.5, "hold": 40, "release": 80},
    }
    HYSTERESIS = 4.0

    def reset(self):
        self.open = False
        self.hold_left = 0.0
        self.env = -80.0
        self.last_db = -80.0
        self.level = -120.0

    def update(self):
        v = self.values
        self.att = time_coef(v["attack"])
        self.rel = time_coef(v["release"])

    def process(self, x):
        v = self.values
        levels = chunk_peaks_db(x)
        self.level = float(levels.max())
        step_ms = CHUNK / SR * 1000
        floor = -v["range"]
        out = np.empty_like(levels)
        env, is_open, hold = self.env, self.open, self.hold_left
        for i, lv in enumerate(levels):
            if lv > v["threshold"]:
                is_open, hold = True, v["hold"]
            elif lv < v["threshold"] - self.HYSTERESIS:
                if hold > 0:
                    hold -= step_ms
                else:
                    is_open = False
            t = 0.0 if is_open else floor
            c = self.att if t > env else self.rel
            env = c * env + (1 - c) * t
            out[i] = max(env, floor)
        self.env, self.open, self.hold_left = env, is_open, hold
        y = x * ramp_gain(self.last_db, out)
        self.last_db = float(out[-1])
        return y

    def meters(self):
        return {"level": self.level, "open": self.open, "gr": float(self.env)}


class DeEsser(Effect):
    kind = "deesser"
    name = "De-esser"
    blurb = "Softens harsh S and T sounds without dulling the rest of your voice."
    params = [
        Param("freq", "Frequency", 3000, 12000, 6500.0, "Hz", log=True),
        Param("threshold", "Threshold", -60, 0, -30.0, "dB", step=0.5),
        Param("amount", "Max cut", 0, 24, 8.0, "dB", step=0.5),
    ]
    presets = {
        "Light": {"freq": 7000, "threshold": -26, "amount": 5},
        "Standard": {"freq": 6500, "threshold": -30, "amount": 8},
        "Strong": {"freq": 5500, "threshold": -36, "amount": 14},
    }

    def reset(self):
        self.zi = None
        self.env = 0.0
        self.last_db = 0.0
        self.gr = 0.0

    def update(self):
        self.sos = butter(2, self.values["freq"], "low", fs=SR, output="sos")
        if self.zi is None:
            self.zi = np.zeros((self.sos.shape[0], 2))
        self.att = time_coef(0.5)
        self.rel = time_coef(60)

    def process(self, x):
        v = self.values
        low, self.zi = sosfilt(self.sos, x, zi=self.zi)
        high = x - low
        over = chunk_peaks_db(high) - v["threshold"]
        target = np.clip(-0.75 * over, -v["amount"], 0.0)
        env, att, rel = self.env, self.att, self.rel
        out = np.empty_like(target)
        for i, t in enumerate(target):
            env = att * env + (1 - att) * t if t < env else rel * env + (1 - rel) * t
            out[i] = env
        self.env = env
        self.gr = float(out.min())
        y = low + high * ramp_gain(self.last_db, out)
        self.last_db = float(out[-1])
        return y.astype(np.float32)

    def meters(self):
        return {"gr": self.gr}


class Limiter(Effect):
    kind = "limiter"
    name = "Limiter"
    blurb = "A safety ceiling: nothing ever gets louder than this, so no clipping."
    params = [
        Param("drive", "Input gain", 0, 24, 0.0, "dB", step=0.5),
        Param("ceiling", "Ceiling", -24, 0, -1.0, "dB", step=0.1),
        Param("release", "Release", 10, 500, 60.0, "ms", log=True),
    ]
    presets = {
        "Safety": {"drive": 0, "ceiling": -1, "release": 60},
        "Loud": {"drive": 6, "ceiling": -1, "release": 80},
        "Maximum": {"drive": 12, "ceiling": -0.5, "release": 120},
    }

    def reset(self):
        self.delay = np.zeros(CHUNK, dtype=np.float32)
        self.prev_target = 1.0
        self.g = 1.0
        self.gr = 0.0

    def update(self):
        self.drive = float(db_to_lin(self.values["drive"]))
        self.ceil = float(db_to_lin(self.values["ceiling"]))
        self.rel = time_coef(self.values["release"])

    def process(self, x):
        x = x * self.drive
        # Delay the audio by one chunk so the gain can start falling before a peak arrives.
        xd = np.concatenate((self.delay, x))[: len(x)]
        self.delay = x[-CHUNK:].copy()
        peaks = np.abs(x.reshape(-1, CHUNK)).max(axis=1)
        ahead = np.minimum(1.0, self.ceil / np.maximum(peaks, 1e-9))
        now = np.concatenate(([self.prev_target], ahead[:-1]))
        self.prev_target = float(ahead[-1])
        need = np.minimum(now, ahead)
        g, rel = self.g, self.rel
        ends = np.empty_like(need)
        for i, n in enumerate(need):
            g = min(n, g + (1 - g) * (1 - rel))
            ends[i] = g
        start = np.concatenate(([self.g], ends[:-1]))
        self.g = g
        t = np.arange(1, CHUNK + 1, dtype=np.float32) / CHUNK
        gain = (start[:, None] + (ends - start)[:, None] * t).reshape(-1)
        self.gr = float(lin_to_db(ends.min()))
        return np.clip(xd * gain, -self.ceil, self.ceil).astype(np.float32)

    def meters(self):
        return {"gr": self.gr}

    @property
    def latency(self):
        return CHUNK
