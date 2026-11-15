"""Six-band parametric EQ built from RBJ cookbook biquads."""
import numpy as np
from scipy.signal import sosfilt

from .base import SR, Effect, Param, db_to_lin

# (type, default freq, default Q, enabled by default)
BANDS = [
    ("lowcut", 80.0, 0.71, True),
    ("lowshelf", 120.0, 0.71, True),
    ("bell", 350.0, 1.0, True),
    ("bell", 2000.0, 1.0, True),
    ("bell", 5000.0, 1.0, True),
    ("highshelf", 10000.0, 0.71, True),
]
IDENTITY = np.array([1, 0, 0, 1, 0, 0], dtype=np.float64)


def biquad(kind, f, gain_db, q):
    """Return one second-order section [b0 b1 b2 a0 a1 a2], normalised."""
    w = 2 * np.pi * min(f, SR * 0.49) / SR
    cw, sw = np.cos(w), np.sin(w)
    alpha = sw / (2 * q)
    a = 10 ** (gain_db / 40)
    if kind == "lowcut":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
        d = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "bell":
        b = [1 + alpha * a, -2 * cw, 1 - alpha * a]
        d = [1 + alpha / a, -2 * cw, 1 - alpha / a]
    elif kind == "lowshelf":
        sa = 2 * np.sqrt(a) * alpha
        b = [a * ((a + 1) - (a - 1) * cw + sa), 2 * a * ((a - 1) - (a + 1) * cw),
             a * ((a + 1) - (a - 1) * cw - sa)]
        d = [(a + 1) + (a - 1) * cw + sa, -2 * ((a - 1) + (a + 1) * cw),
             (a + 1) + (a - 1) * cw - sa]
    else:  # highshelf
        sa = 2 * np.sqrt(a) * alpha
        b = [a * ((a + 1) + (a - 1) * cw + sa), -2 * a * ((a - 1) + (a + 1) * cw),
             a * ((a + 1) + (a - 1) * cw - sa)]
        d = [(a + 1) - (a - 1) * cw + sa, 2 * ((a - 1) - (a + 1) * cw),
             (a + 1) - (a - 1) * cw - sa]
    return np.array(b + d, dtype=np.float64) / d[0]


def _band_params():
    out = []
    for i, (kind, f, q, on) in enumerate(BANDS, 1):
        out += [
            Param(f"b{i}_on", f"Band {i}", 0, 1, on),
            Param(f"b{i}_freq", "Freq", 20, 20000, f, "Hz", log=True),
            Param(f"b{i}_gain", "Gain", -18, 18, 0.0, "dB", step=0.1),
            Param(f"b{i}_q", "Q", 0.3, 8, q, log=True),
        ]
    return out


def _preset(gains=(), freqs=(), qs=(), on=(), out=0.0):
    """Build a preset from per-band overrides given as {band_index: value} dicts."""
    p = {"output": out}
    for i, (_, f, q, en) in enumerate(BANDS, 1):
        p[f"b{i}_on"] = dict(on).get(i, en)
        p[f"b{i}_freq"] = dict(freqs).get(i, f)
        p[f"b{i}_gain"] = dict(gains).get(i, 0.0)
        p[f"b{i}_q"] = dict(qs).get(i, q)
    return p


class ParametricEQ(Effect):
    kind = "eq"
    name = "Equalizer"
    blurb = "Shape the tone of your voice. Drag the dots on the graph."
    params = _band_params() + [Param("output", "Output", -12, 12, 0.0, "dB", step=0.1)]
    presets = {
        "Flat": _preset(on={1: False}),
        "Voice clarity": _preset(gains={2: -1.5, 3: -2.5, 4: 1.5, 5: 3.0, 6: 2.0},
                                 freqs={3: 300, 5: 4500}),
        "Broadcast": _preset(gains={2: 3.0, 3: -3.0, 4: 1.0, 5: 3.5, 6: 3.0},
                             freqs={1: 70, 2: 110, 3: 400, 5: 3500, 6: 12000}, qs={3: 1.4}),
        "Warm podcast": _preset(gains={2: 2.5, 3: -1.5, 4: -1.0, 5: 1.5, 6: -1.0},
                                freqs={2: 150, 3: 450, 4: 2500, 5: 4000, 6: 9000}),
        "Remove mud": _preset(gains={3: -5.0, 4: 1.0}, freqs={1: 100, 3: 280}, qs={3: 1.6}),
        "Bright & airy": _preset(gains={2: -1.0, 5: 2.0, 6: 5.0}, freqs={6: 12000}),
        "Telephone": _preset(gains={4: 6.0, 6: -18.0, 2: -12.0},
                             freqs={1: 400, 2: 500, 4: 1500, 6: 3400}, qs={1: 1.2, 4: 0.8}),
        "Bass boost": _preset(gains={2: 6.0, 3: -1.0}, freqs={2: 100, 3: 400}),
    }

    def reset(self):
        self.zi = np.zeros((len(BANDS), 2))

    def update(self):
        v = self.values
        sos = []
        for i, (kind, _, _, _) in enumerate(BANDS, 1):
            if not v[f"b{i}_on"] or (kind != "lowcut" and abs(v[f"b{i}_gain"]) < 0.05):
                sos.append(IDENTITY)
            else:
                sos.append(biquad(kind, v[f"b{i}_freq"], v[f"b{i}_gain"], v[f"b{i}_q"]))
        self.sos = np.array(sos)
        self.out_gain = float(db_to_lin(v["output"]))

    def process(self, x):
        y, self.zi = sosfilt(self.sos, x, zi=self.zi)
        return (y * self.out_gain).astype(np.float32)

    def describe(self):
        d = super().describe()
        d["bands"] = [k for k, *_ in BANDS]
        return d
