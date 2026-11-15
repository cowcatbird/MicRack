from .denoise import NoiseRemover
from .dynamics import Compressor, DeEsser, Limiter, NoiseGate
from .eq import ParametricEQ
from .pitch import PitchShifter
from .vst import VSTPlugin, find_plugins

# Order here is the order they appear in the "Add effect" menu.
BUILTINS = {cls.kind: cls for cls in
            (NoiseRemover, NoiseGate, ParametricEQ, Compressor, DeEsser, PitchShifter, Limiter)}


def create(state):
    """Build an effect from a saved state dict."""
    if state["kind"] == "vst":
        fx = VSTPlugin(path=state["path"], state=state.get("state"))
    else:
        fx = BUILTINS[state["kind"]](state.get("values"))
        if state.get("values"):
            fx.preset = state.get("preset")
        elif state.get("preset"):
            fx.apply_preset(state["preset"])
    fx.enabled = state.get("enabled", True)
    return fx
