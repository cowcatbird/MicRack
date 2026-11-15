"""Audio engine: microphone -> effect chain -> virtual cable (+ optional monitor)."""
import queue
import threading
import time
from collections import deque

import numpy as np
import sounddevice as sd

from .dsp.base import BLOCK, SR, db_to_lin, lin_to_db

VIRTUAL_HINTS = ("cable input", "voicemeeter", "vb-audio")
_MMDEVICES = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render"
_PKEY_NAME = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"
_PKEY_IFACE = "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"


class Fifo:
    """Thread-safe sample queue between the processing thread and an output device.

    Input and output devices run on separate clocks, so the fill level slowly
    drifts. Overfilling drops the oldest audio; running dry plays silence until
    a small cushion has built up again.
    """

    def __init__(self, target=BLOCK * 2, maximum=BLOCK * 8):
        self.target, self.maximum = target, maximum
        self.chunks = deque()
        self.count = 0
        self.primed = False
        self.lock = threading.Lock()

    def write(self, x):
        with self.lock:
            self.chunks.append(x)
            self.count += len(x)
            while self.count > self.maximum:
                drop = self.chunks.popleft()
                self.count -= len(drop)

    def read(self, n):
        out = np.zeros(n, dtype=np.float32)
        with self.lock:
            if not self.primed:
                if self.count < self.target:
                    return out
                self.primed = True
            got = 0
            while got < n and self.chunks:
                c = self.chunks[0]
                take = min(n - got, len(c))
                out[got:got + take] = c[:take]
                got += take
                if take == len(c):
                    self.chunks.popleft()
                else:
                    self.chunks[0] = c[take:]
                self.count -= take
            if got < n:
                self.primed = False
        return out

    def clear(self):
        with self.lock:
            self.chunks.clear()
            self.count = 0
            self.primed = False


def cable_installed():
    """True if Windows has an active virtual-cable playback device.

    Reads the endpoint list from the registry, so it can be polled while audio
    is running (PortAudio only sees new devices after a full re-initialise).
    """
    try:
        import winreg
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _MMDEVICES)
    except OSError:
        return False
    i = 0
    while True:
        try:
            sub = winreg.EnumKey(root, i)
        except OSError:
            return False
        i += 1
        try:
            if winreg.QueryValueEx(winreg.OpenKey(root, sub), "DeviceState")[0] & 0xF != 1:
                continue
            props = winreg.OpenKey(root, sub + r"\Properties")
            text = " ".join(str(winreg.QueryValueEx(props, k)[0]) for k in (_PKEY_NAME, _PKEY_IFACE))
        except OSError:
            continue
        if any(h in text.lower() for h in VIRTUAL_HINTS):
            return True


def _wasapi_index():
    for i, api in enumerate(sd.query_hostapis()):
        if "WASAPI" in api["name"]:
            return i
    return None


def list_devices(rescan=False):
    """Inputs and outputs on the best host API. Rescanning needs all streams closed."""
    if rescan:
        sd._terminate()
        sd._initialize()
    api = _wasapi_index()
    devs = sd.query_devices()
    if api is None:
        api = sd.default.hostapi
    info = sd.query_hostapis(api)
    ins, outs = [], []
    for i, d in enumerate(devs):
        if d["hostapi"] != api:
            continue
        entry = {"name": d["name"], "virtual": any(h in d["name"].lower() for h in VIRTUAL_HINTS)}
        if d["max_input_channels"] > 0:
            ins.append(entry)
        if d["max_output_channels"] > 0:
            outs.append(entry)
    default_in = devs[info["default_input_device"]]["name"] if info["default_input_device"] >= 0 else None
    default_out = devs[info["default_output_device"]]["name"] if info["default_output_device"] >= 0 else None
    return {"inputs": ins, "outputs": outs, "default_input": default_in, "default_output": default_out}


def _resolve(name, kind):
    api = _wasapi_index()
    key = "max_input_channels" if kind == "input" else "max_output_channels"
    for i, d in enumerate(sd.query_devices()):
        if d[key] > 0 and d["name"] == name and (api is None or d["hostapi"] == api):
            return i, d
    raise RuntimeError(f"Can't find the {kind} device \"{name}\". Is it plugged in?")


def _extra(dev):
    api = sd.query_hostapis(dev["hostapi"])["name"]
    return sd.WasapiSettings(auto_convert=True) if "WASAPI" in api else None


class Engine:
    def __init__(self):
        self.chain = []
        self.lock = threading.RLock()
        self.input_name = None
        self.output_name = None
        self.monitor_name = None
        self.monitor = False
        self.input_gain = 1.0
        self.output_gain = 1.0
        self.muted = False
        self.error = None
        self.streams = []
        self.q = queue.Queue(maxsize=64)
        self.out_fifo = Fifo()
        self.mon_fifo = Fifo()
        self.levels = {"in": -120.0, "out": -120.0, "fx": {}}
        self.cpu = 0.0
        self.running = False
        self.worker = None

    # --- chain -----------------------------------------------------------
    def set_chain(self, chain):
        with self.lock:
            self.chain = chain

    def find(self, fx_id):
        with self.lock:
            return next((fx for fx in self.chain if fx.id == fx_id), None)

    # --- streams ---------------------------------------------------------
    def start(self):
        self.stop()
        self.error = None
        self.running = True
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()
        try:
            self._open_streams()
        except Exception as e:
            self.error = str(e)
            self._close_streams()

    def stop(self):
        self.running = False
        self._close_streams()
        if self.worker:
            self.worker.join(timeout=1)
            self.worker = None
        self.out_fifo.clear()
        self.mon_fifo.clear()

    def _close_streams(self):
        for s in self.streams:
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        self.streams = []

    def _open_streams(self):
        if not self.input_name:
            raise RuntimeError("Choose a microphone to get started.")
        i_idx, i_dev = _resolve(self.input_name, "input")
        ch_in = min(2, i_dev["max_input_channels"])
        s = sd.InputStream(device=i_idx, channels=ch_in, samplerate=SR, blocksize=BLOCK,
                           dtype="float32", latency="low", callback=self._on_input,
                           extra_settings=_extra(i_dev))
        self.streams.append(s)
        outs = []
        if self.output_name:
            outs.append((self.output_name, self.out_fifo))
        if self.monitor and self.monitor_name:
            outs.append((self.monitor_name, self.mon_fifo))
        for name, fifo in outs:
            o_idx, o_dev = _resolve(name, "output")
            self.streams.append(sd.OutputStream(
                device=o_idx, channels=min(2, o_dev["max_output_channels"]), samplerate=SR,
                dtype="float32", latency="low", callback=self._make_output(fifo),
                extra_settings=_extra(o_dev)))
        for s in self.streams:
            s.start()

    def _on_input(self, indata, frames, time_info, status):
        try:
            self.q.put_nowait(indata.mean(axis=1).copy())
        except queue.Full:
            pass

    @staticmethod
    def _make_output(fifo):
        def callback(outdata, frames, time_info, status):
            outdata[:] = fifo.read(frames)[:, None]
        return callback

    # --- processing ------------------------------------------------------
    def _work(self):
        acc = np.zeros(0, dtype=np.float32)
        while self.running:
            try:
                data = self.q.get(timeout=0.2)
            except queue.Empty:
                continue
            if self.q.qsize() > 10:      # fell behind: skip ahead rather than lag forever
                while not self.q.empty():
                    data = self.q.get_nowait()
                acc = acc[:0]
            acc = np.concatenate((acc, data))
            while len(acc) >= BLOCK:
                block, acc = acc[:BLOCK], acc[BLOCK:]
                self._process(block)

    def _process(self, x):
        t0 = time.perf_counter()
        x = x * self.input_gain
        self.levels["in"] = self._meter(self.levels["in"], x)
        with self.lock:
            chain = list(self.chain)
        fx_levels = self.levels["fx"]
        for fx in chain:
            if fx.enabled:
                try:
                    x = fx.process(x)
                except Exception as e:
                    fx.enabled = False
                    fx.error = str(e)
            fx_levels[fx.id] = self._meter(fx_levels.get(fx.id, -120.0), x)
        x = np.clip(x * (0.0 if self.muted else self.output_gain), -1.0, 1.0).astype(np.float32)
        self.levels["out"] = self._meter(self.levels["out"], x)
        self.out_fifo.write(x)
        if self.monitor:
            self.mon_fifo.write(x)
        load = (time.perf_counter() - t0) / (BLOCK / SR)
        self.cpu = 0.9 * self.cpu + 0.1 * load

    @staticmethod
    def _meter(prev, x):
        peak = float(lin_to_db(np.abs(x).max() if len(x) else 0.0))
        return peak if peak > prev else max(peak, prev - 1.5)   # ~150 dB/s fall

    def set_gain(self, which, db):
        setattr(self, f"{which}_gain", float(db_to_lin(db)))

    def latency_ms(self):
        with self.lock:
            fx_lat = sum(fx.latency for fx in self.chain if fx.enabled)
        return (fx_lat + BLOCK * 2 + self.out_fifo.target) / SR * 1000
