"""Hosting third-party VST3 plugins through Spotify's pedalboard."""
import base64
import os
import subprocess
import sys
import threading

import numpy as np
import pedalboard

from .base import BLOCK, SR, Effect

MAX_PARAMS = 40
SEARCH_DIRS = [r"C:\Program Files\Common Files\VST3",
               os.path.expandvars(r"%LOCALAPPDATA%\Programs\Common\VST3")]


def find_plugins():
    """List installed .vst3 bundles as (name, path), sorted by name."""
    found = []
    for root in SEARCH_DIRS:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            for d in list(dirnames):
                if d.lower().endswith(".vst3"):
                    found.append((d[:-5], os.path.join(dirpath, d)))
                    dirnames.remove(d)   # don't descend into the bundle itself
            for f in filenames:          # older single-file plugins
                if f.lower().endswith(".vst3"):
                    found.append((f[:-5], os.path.join(dirpath, f)))
    return sorted(found, key=lambda t: t[0].lower())


def _visible(name):
    n = name.lower()
    return not (n.startswith("midi") or n.startswith("cc ") or n in ("bypass",))


class VSTPlugin(Effect):
    kind = "vst"
    blurb = "Third-party VST3 plugin."

    def __init__(self, values=None, path=None, state=None):
        self.path = path
        self.plugin = pedalboard.load_plugin(path)
        if getattr(self.plugin, "is_instrument", False) and not getattr(self.plugin, "is_effect", True):
            raise ValueError(f"{self.plugin.name} is an instrument, not an effect")
        if state:
            self.plugin.raw_state = base64.b64decode(state)
        self.name = self.plugin.name
        self.blurb = getattr(self.plugin, "manufacturer_name", "") or "VST3 plugin"
        self.param_names = [n for n in self.plugin.parameters if _visible(n)][:MAX_PARAMS]
        self.channels = 2
        self.editor = None
        self.lock = threading.Lock()
        super().__init__()

    def set(self, key, value):
        p = self.plugin.parameters.get(key)
        if p is not None:
            p.raw_value = float(min(max(value, 0.0), 1.0))

    def apply_preset(self, name):
        pass

    def process(self, x):
        with self.lock:
            y = self.plugin.process(np.repeat(x[None, :], self.channels, axis=0), SR,
                                    buffer_size=BLOCK, reset=False)
        if y.shape[-1] < len(x):
            y = np.pad(y, ((0, 0), (len(x) - y.shape[-1], 0)))
        return y[:, : len(x)].mean(axis=0).astype(np.float32)

    def describe(self):
        d = super().describe()
        d["params"] = []
        d["values"] = {}
        for n in self.param_names:
            p = self.plugin.parameters[n]
            d["params"].append({"key": n, "label": n.replace("_", " ").capitalize(),
                                "lo": 0, "hi": 1, "default": p.raw_value, "unit": "",
                                "vst": True})
            d["values"][n] = p.raw_value
        d["display"] = self.display_values()
        d["path"] = self.path
        d["has_editor"] = True
        return d

    def display_values(self):
        out = {}
        for n in self.param_names:
            try:
                out[n] = self.plugin.parameters[n].string_value.replace("\u202f", " ")
            except Exception:
                out[n] = ""
        return out

    def state(self):
        return {"kind": "vst", "enabled": self.enabled, "path": self.path,
                "state": base64.b64encode(self.plugin.raw_state).decode()}

    def open_editor(self, on_change=None):
        """Show the plugin's own window in a helper process and mirror its state back."""
        if self.editor and self.editor.poll() is None:
            return
        if getattr(sys, "frozen", False):        # packaged MicRack.exe
            cmd = [sys.executable, "--vst-editor", self.path]
        else:
            script = os.path.join(os.path.dirname(os.path.dirname(__file__)), "vst_editor.py")
            cmd = [sys.executable, script, self.path]
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.editor = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       text=True, creationflags=flags)
        self.editor.stdin.write(base64.b64encode(self.plugin.raw_state).decode() + "\n")
        self.editor.stdin.flush()

        def pump(proc=self.editor):
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = base64.b64decode(line)
                    with self.lock:
                        self.plugin.raw_state = data
                    if on_change:
                        on_change(self)
                except Exception:
                    pass
        threading.Thread(target=pump, daemon=True).start()
