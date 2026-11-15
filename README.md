# MicRack

Live effects for your microphone. MicRack takes your mic, runs it through a
chain of effects, and sends the result to a virtual microphone that Discord,
Zoom, OBS or any other app can use.

## Download

Grab `MicRack-<version>-windows-x64.zip` from the
[latest release](https://github.com/cowcatbird/MicRack/releases/latest), unzip it, and run
`MicRack.exe`. No Python needed. The app isn't code-signed, so Windows may warn you the first
time: click **More info → Run anyway**.

## Run from source

1. First time only: double-click `setup.bat` (needs Python 3.10+).
2. Double-click `MicRack.bat`.

## Make a release

1. Bump `__version__` in `micrack/__init__.py` and add a `## vX.Y.Z` section to `CHANGELOG.md`.
2. Commit, then tag and push: `git tag v0.2.0 && git push origin main v0.2.0`.

GitHub Actions builds `MicRack.exe` and publishes the release with the zip attached.
To build locally instead: `pip install pyinstaller` then `python -m PyInstaller MicRack.spec`.

## Use it as a microphone in other apps

Windows can't make a new microphone on its own, so MicRack sends audio through
a free virtual cable driver:

1. Install **VB-CABLE** from https://vb-audio.com/Cable/ and restart your PC.
2. In MicRack, set **Send to** to `CABLE Input`.
3. In Discord / Zoom / OBS, choose `CABLE Output` as the microphone.

Turn on **Listen to yourself** (with headphones) to hear what you sound like.

## Built-in effects

| Effect | What it does |
| --- | --- |
| Noise Remover | RNNoise AI denoiser, plus an optional gate that only opens for speech |
| Noise Gate | Mutes the mic between words |
| Equalizer | 6-band parametric EQ with a draggable graph and presets |
| Compressor | Evens out loud and quiet parts |
| De-esser | Softens harsh S and T sounds |
| Pitch & Formant | Phase-vocoder pitch shift with independent formant control (adds ~43 ms) |
| Limiter | Hard ceiling so nothing clips |

You can also add any **VST3 effect** you have installed (Add effect → Your
VST3 plugins). Its main controls appear in the rack, and *Open plugin window*
shows the plugin's own interface.

Drag modules by the dotted handle to reorder them. Save the whole chain as a
**Rack** to switch setups in one click. Settings save automatically to
`%APPDATA%\MicRack`.

## Layout

```
app.py               window + bridge startup
micrack/engine.py    audio devices, threads, metering
micrack/api.py       functions the UI calls, racks, saved settings
micrack/dsp/         the effects (one file per family)
micrack/bin/         rnnoise.dll (Xiph RNNoise, BSD licence)
ui/                  the interface (HTML/CSS/JS)
```
