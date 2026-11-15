"""The bridge the UI talks to (exposed to JavaScript as window.pywebview.api)."""
import json
import os
import re
import threading

from . import dsp
from .dsp.base import db_to_lin, lin_to_db
from .engine import Engine, cable_installed, list_devices

APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "MicRack")
SETTINGS = os.path.join(APP_DIR, "settings.json")
PRESET_DIR = os.path.join(APP_DIR, "racks")
CABLE_URL = "https://vb-audio.com/Cable/"


def _fx(kind, preset=None):
    return {"kind": kind, "preset": preset, "enabled": True}


RACKS = {
    "Clean voice": [_fx("denoise", "Full"), _fx("gate", "Soft"), _fx("eq", "Voice clarity"),
                    _fx("compressor", "Vocal"), _fx("deesser", "Standard"), _fx("limiter", "Safety")],
    "Podcast": [_fx("denoise", "Full"), _fx("eq", "Warm podcast"), _fx("compressor", "Broadcast"),
                _fx("deesser", "Standard"), _fx("limiter", "Loud")],
    "Streamer": [_fx("denoise", "Full + voice gate"), _fx("eq", "Broadcast"),
                 _fx("compressor", "Broadcast"), _fx("deesser", "Standard"), _fx("limiter", "Loud")],
    "Deep voice": [_fx("denoise", "Full"), _fx("pitch", "Deeper"), _fx("eq", "Remove mud"),
                   _fx("compressor", "Vocal"), _fx("limiter", "Safety")],
    "Chipmunk": [_fx("denoise", "Full"), _fx("pitch", "Chipmunk"), _fx("compressor", "Vocal"),
                 _fx("limiter", "Safety")],
    "Old radio": [_fx("denoise", "Full"), _fx("eq", "Telephone"), _fx("compressor", "Squash"),
                  _fx("limiter", "Safety")],
    "Empty": [],
}


def _safe_name(name):
    return re.sub(r'[\\/:*?"<>|]+', "", name).strip()[:60]


class Api:
    def __init__(self):
        self._engine = Engine()
        self._window = None
        self._dirty = False
        self._rack_name = "Clean voice"
        self._cable_pending = False
        self._cable_just_connected = False
        os.makedirs(PRESET_DIR, exist_ok=True)
        self._load_settings()
        threading.Thread(target=self._autosave, daemon=True).start()

    # --- persistence -----------------------------------------------------
    def _load_settings(self):
        e = self._engine
        try:
            with open(SETTINGS, encoding="utf-8") as f:
                s = json.load(f)
        except (OSError, ValueError):
            s = {}
        devs = list_devices()
        names_in = [d["name"] for d in devs["inputs"]]
        names_out = [d["name"] for d in devs["outputs"]]
        virtual = next((d["name"] for d in devs["outputs"] if d["virtual"]), None)
        e.input_name = s.get("input") if s.get("input") in names_in else devs["default_input"]
        e.output_name = s.get("output") if s.get("output") in names_out else virtual
        self._cable_pending = bool(s.get("cable_pending")) and not virtual
        if s.get("cable_pending") and virtual:
            e.output_name = virtual       # setup was waiting on a restart; finish it
            self._cable_just_connected = True
        e.monitor_name = (s.get("monitor_device") if s.get("monitor_device") in names_out
                          else devs["default_output"])
        e.monitor = bool(s.get("monitor", False))
        e.set_gain("input", s.get("input_gain", 0.0))
        e.set_gain("output", s.get("output_gain", 0.0))
        self._rack_name = s.get("rack_name", self._rack_name)
        chain = self._build(s["chain"]) if "chain" in s else self._build(RACKS["Clean voice"])
        e.set_chain(chain)
        e.start()

    def _build(self, states):
        chain = []
        for st in states:
            try:
                chain.append(dsp.create(st))
            except Exception as ex:
                print("Skipping effect:", st.get("kind"), ex)
        return chain

    def _settings(self):
        e = self._engine
        return {
            "input": e.input_name, "output": e.output_name, "monitor_device": e.monitor_name,
            "monitor": e.monitor, "input_gain": float(lin_to_db(e.input_gain)),
            "output_gain": float(lin_to_db(e.output_gain)), "rack_name": self._rack_name,
            "cable_pending": self._cable_pending,
            "chain": [fx.state() for fx in e.chain],
        }

    def _save(self):
        tmp = SETTINGS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self._settings(), f, indent=1)
        os.replace(tmp, SETTINGS)

    def _autosave(self):
        while True:
            threading.Event().wait(1.5)
            if self._dirty:
                self._dirty = False
                try:
                    self._save()
                except OSError:
                    pass

    def _touch(self):
        self._dirty = True

    def _shutdown(self):
        try:
            self._save()
        except OSError:
            pass
        self._engine.stop()

    # --- reading ---------------------------------------------------------
    def get_state(self):
        e = self._engine
        return {
            "chain": [fx.describe() for fx in e.chain],
            "devices": list_devices(),
            "input": e.input_name, "output": e.output_name,
            "monitor_device": e.monitor_name, "monitor": e.monitor, "muted": e.muted,
            "input_gain": round(float(lin_to_db(e.input_gain)), 1),
            "output_gain": round(float(lin_to_db(e.output_gain)), 1),
            "builtins": [{"kind": k, "name": c.name, "blurb": c.blurb}
                         for k, c in dsp.BUILTINS.items()],
            "racks": {"builtin": list(RACKS), "user": self._user_racks()},
            "rack_name": self._rack_name,
            "cable_pending": self._cable_pending,
            "cable_just_connected": self._cable_just_connected,
            "error": e.error,
        }

    def get_meters(self):
        e = self._engine
        fx = {}
        for f in e.chain:
            m = dict(f.meters()) if f.enabled else {}
            m["level"] = e.levels["fx"].get(f.id, -120.0)
            if getattr(f, "error", None):
                m["error"] = f.error
            fx[f.id] = m
        return {"in": e.levels["in"], "out": e.levels["out"], "cpu": e.cpu, "fx": fx,
                "latency": round(e.latency_ms()), "error": e.error}

    def list_vst(self):
        return [{"name": n, "path": p} for n, p in dsp.find_plugins()]

    # --- effects ---------------------------------------------------------
    def set_param(self, fx_id, key, value):
        fx = self._engine.find(fx_id)
        if not fx:
            return None
        fx.set(key, value)
        self._touch()
        return fx.display_values() if fx.kind == "vst" else None

    def set_enabled(self, fx_id, enabled):
        fx = self._engine.find(fx_id)
        if fx:
            fx.enabled = bool(enabled)
            fx.error = None
            self._touch()

    def apply_preset(self, fx_id, name):
        fx = self._engine.find(fx_id)
        if not fx:
            return None
        fx.apply_preset(name)
        self._touch()
        return fx.describe()

    def add_fx(self, kind, index=None):
        fx = dsp.create({"kind": kind, "preset": next(iter(dsp.BUILTINS[kind].presets), None)})
        return self._insert(fx, index)

    def add_vst(self, path, index=None):
        try:
            fx = dsp.create({"kind": "vst", "path": path})
        except Exception as ex:
            return {"error": f"Couldn't load that plugin: {ex}"}
        return self._insert(fx, index)

    def browse_vst(self):
        import webview
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN, directory=r"C:\Program Files\Common Files\VST3",
            file_types=("VST3 plugins (*.vst3)",))
        if not result:
            return None
        path = result[0] if isinstance(result, (list, tuple)) else result
        # Most VST3s are bundles (a folder named X.vst3 holding the real X.vst3);
        # load the outermost bundle so the plugin finds its resources.
        parts = os.path.normpath(path).split(os.sep)
        for i, part in enumerate(parts):
            if part.lower().endswith(".vst3"):
                path = os.sep.join(parts[: i + 1])
                break
        else:
            return {"error": "Pick a file that ends in .vst3."}
        return self.add_vst(path)

    # --- virtual cable setup ----------------------------------------------
    def start_cable_setup(self):
        """Open the VB-CABLE download page and remember that setup is under way."""
        import webbrowser
        webbrowser.open(CABLE_URL)
        self._cable_pending = True
        self._touch()

    def cable_status(self):
        """Cheap check the UI polls while waiting for the driver install."""
        return {"installed": cable_installed()}

    def finish_cable_setup(self):
        """Re-scan devices, route output to the cable. Returns state, or None if
        Windows hasn't exposed the device to apps yet (usually needs a restart)."""
        e = self._engine
        e.stop()
        devs = list_devices(rescan=True)
        virtual = next((d["name"] for d in devs["outputs"] if d["virtual"]), None)
        if virtual:
            e.output_name = virtual
            self._cable_pending = False
        e.start()
        self._touch()
        return self.get_state() if virtual else None

    def ack_cable_connected(self):
        self._cable_just_connected = False

    def cancel_cable_setup(self):
        self._cable_pending = False
        self._touch()

    def open_sound_settings(self):
        """Classic Sound control panel, Recording tab (where devices can be renamed)."""
        import subprocess
        subprocess.Popen(["control", "mmsys.cpl,,1"])

    def open_url(self, url):
        if url.startswith("https://"):
            import webbrowser
            webbrowser.open(url)

    def _insert(self, fx, index):
        e = self._engine
        with e.lock:
            chain = list(e.chain)
            chain.insert(len(chain) if index is None else int(index), fx)
            e.chain = chain
        self._touch()
        return fx.describe()

    def remove_fx(self, fx_id):
        e = self._engine
        with e.lock:
            e.chain = [fx for fx in e.chain if fx.id != fx_id]
        self._touch()

    def move_fx(self, fx_id, index):
        e = self._engine
        with e.lock:
            chain = list(e.chain)
            fx = next((f for f in chain if f.id == fx_id), None)
            if not fx:
                return
            chain.remove(fx)
            chain.insert(max(0, min(int(index), len(chain))), fx)
            e.chain = chain
        self._touch()

    def open_editor(self, fx_id):
        fx = self._engine.find(fx_id)
        if fx and fx.kind == "vst":
            fx.open_editor(on_change=lambda _: self._touch())

    def get_display(self, fx_id):
        fx = self._engine.find(fx_id)
        if fx and fx.kind == "vst":
            return {"values": fx.describe()["values"], "display": fx.display_values()}
        return None

    # --- devices & levels ------------------------------------------------
    def set_device(self, role, name):
        e = self._engine
        setattr(e, {"input": "input_name", "output": "output_name",
                    "monitor": "monitor_name"}[role], name or None)
        e.start()
        self._touch()
        return e.error

    def set_monitor(self, on):
        self._engine.monitor = bool(on)
        self._engine.start()
        self._touch()
        return self._engine.error

    def set_gain(self, which, db):
        self._engine.set_gain(which, max(-24.0, min(24.0, float(db))))
        self._touch()

    def set_muted(self, muted):
        self._engine.muted = bool(muted)

    def rescan_devices(self):
        e = self._engine
        e.stop()
        list_devices(rescan=True)
        e.start()
        return self.get_state()

    # --- rack presets ----------------------------------------------------
    def _user_racks(self):
        try:
            return sorted(f[:-5] for f in os.listdir(PRESET_DIR) if f.endswith(".json"))
        except OSError:
            return []

    def load_rack(self, name):
        if name in RACKS:
            states = RACKS[name]
        else:
            try:
                with open(os.path.join(PRESET_DIR, _safe_name(name) + ".json"), encoding="utf-8") as f:
                    states = json.load(f)
            except (OSError, ValueError):
                return self.get_state()
        self._engine.set_chain(self._build(states))
        self._rack_name = name
        self._touch()
        return self.get_state()

    def save_rack(self, name):
        name = _safe_name(name)
        if not name:
            return {"error": "Give the rack a name first."}
        with open(os.path.join(PRESET_DIR, name + ".json"), "w", encoding="utf-8") as f:
            json.dump([fx.state() for fx in self._engine.chain], f, indent=1)
        self._rack_name = name
        self._touch()
        return self.get_state()

    def delete_rack(self, name):
        try:
            os.remove(os.path.join(PRESET_DIR, _safe_name(name) + ".json"))
        except OSError:
            pass
        return self.get_state()
