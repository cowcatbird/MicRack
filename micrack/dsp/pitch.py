"""Pitch and formant shifter.

A phase vocoder with identity phase locking (Laroche & Dolson, 1999) moves the
harmonics, while a cepstral spectral envelope is divided out beforehand and put
back afterwards. That separates "which note you sing" (pitch) from "how big
your throat sounds" (formant), so either can be changed on its own.
"""
import numpy as np

from .base import SR, Effect, Param

N = 2048            # FFT size: 43 ms, enough to resolve low male voices
HOP = N // 8        # 87.5% overlap keeps the phase vocoder smooth
LIFTER = int(SR * 0.0012)   # cepstral cutoff, below the period of a 800 Hz voice


def _princarg(p):
    return (p + np.pi) % (2 * np.pi) - np.pi


class PitchShifter(Effect):
    kind = "pitch"
    name = "Pitch & Formant"
    blurb = "Change how high your voice is (pitch) and how big it sounds (formant)."
    params = [
        Param("pitch", "Pitch", -12, 12, 0.0, "st", step=0.1),
        Param("formant", "Formant", -12, 12, 0.0, "st", step=0.1),
        Param("mix", "Mix", 0, 100, 100.0, "%", step=1),
    ]
    presets = {
        "Natural": {"pitch": 0, "formant": 0, "mix": 100},
        "Deeper": {"pitch": -3, "formant": -1.5, "mix": 100},
        "Giant": {"pitch": -7, "formant": -4, "mix": 100},
        "Higher": {"pitch": 3, "formant": 1.5, "mix": 100},
        "Kid": {"pitch": 5, "formant": 4, "mix": 100},
        "Chipmunk": {"pitch": 9, "formant": 9, "mix": 100},
        "Same pitch, bigger": {"pitch": 0, "formant": -3, "mix": 100},
        "Same pitch, smaller": {"pitch": 0, "formant": 3, "mix": 100},
    }

    def reset(self):
        nb = N // 2 + 1
        self.window = np.hanning(N + 1)[:N].astype(np.float64)
        self.norm = 1.0 / (np.sum(self.window ** 2) / HOP)
        self.in_buf = np.zeros(N)
        self.out_acc = np.zeros(N)
        self.pending = np.zeros(0)
        self.ready = np.zeros(HOP)          # primes the output so blocks never run short
        self.prev_phase = np.zeros(nb)
        self.prev_rot = np.zeros(nb)
        self.bins = np.arange(nb)
        self.expected = 2 * np.pi * self.bins * HOP / N
        lift = np.zeros(N)
        taper = np.hanning(2 * LIFTER + 1)[LIFTER:]
        lift[: LIFTER + 1] = taper
        lift[N - LIFTER:] = taper[1:][::-1]
        self.lifter = lift
        self.dry = np.zeros(self.latency)

    def update(self):
        v = self.values
        self.ratio = 2.0 ** (v["pitch"] / 12.0)
        self.fratio = 2.0 ** (v["formant"] / 12.0)
        self.active = abs(v["pitch"]) > 0.01 or abs(v["formant"]) > 0.01

    @property
    def latency(self):
        return N

    def _envelope(self, mag):
        ceps = np.fft.irfft(np.log(mag + 1e-9))
        return np.exp(np.fft.rfft(ceps * self.lifter).real)

    def _frame(self, frame):
        X = np.fft.rfft(frame * self.window)
        mag = np.abs(X)
        phase = np.angle(X)
        ratio, nb = self.ratio, len(mag)

        # Instantaneous frequency (rad/sample) of every bin.
        dphi = _princarg(phase - self.prev_phase - self.expected)
        omega = (self.expected + dphi) / HOP
        self.prev_phase = phase

        env = self._envelope(mag)
        exc = X / env

        if abs(ratio - 1.0) > 1e-4:
            # Peaks own the bins around them and move as one rigid region.
            m = mag
            peaks = np.flatnonzero((m[1:-1] > m[:-2]) & (m[1:-1] >= m[2:])
                                   & (m[1:-1] > m.max() * 1e-4)) + 1
            if len(peaks) == 0:
                peaks = np.array([int(np.argmax(m))])
            owner = np.searchsorted((peaks[:-1] + peaks[1:]) / 2.0, self.bins)
            shift = np.round(peaks * (ratio - 1.0)).astype(int)
            rot_peak = _princarg(self.prev_rot[peaks] + HOP * omega[peaks] * (ratio - 1.0))
            rot = rot_peak[owner]
            self.prev_rot = rot
            target = self.bins + shift[owner]
            ok = (target >= 0) & (target < nb)
            moved = exc[ok] * np.exp(1j * rot[ok])
            t = target[ok]
            exc = (np.bincount(t, moved.real, nb) + 1j * np.bincount(t, moved.imag, nb))
        else:
            self.prev_rot[:] = 0.0

        # Put the (optionally stretched) vocal-tract envelope back.
        env_t = np.interp(self.bins / self.fratio, self.bins, env)
        y = np.fft.irfft(exc * env_t, N)
        return y * self.window * self.norm

    def process(self, x):
        if not self.active:
            if np.any(self.out_acc):
                self.reset()
            return x
        self.pending = np.concatenate((self.pending, x))
        out = [self.ready]
        while len(self.pending) >= HOP:
            self.in_buf = np.concatenate((self.in_buf[HOP:], self.pending[:HOP]))
            self.pending = self.pending[HOP:]
            self.out_acc += self._frame(self.in_buf)
            out.append(self.out_acc[:HOP].copy())
            self.out_acc = np.concatenate((self.out_acc[HOP:], np.zeros(HOP)))
        stream = np.concatenate(out)
        y, self.ready = stream[: len(x)], stream[len(x):]
        mix = self.values["mix"] / 100.0
        if mix < 0.999:
            dry_line = np.concatenate((self.dry, x))
            dry, self.dry = dry_line[: len(x)], dry_line[len(x):]
            y = mix * y + (1 - mix) * dry
        return y.astype(np.float32)
