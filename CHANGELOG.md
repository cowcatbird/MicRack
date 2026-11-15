# Changelog

## v0.1.1

- Fix: MicRack crashed on startup ("Failed to resolve Python.Runtime.Loader.Initialize") when the zip was
  downloaded with a browser and unzipped with Explorer. Windows marks those files as "from the internet" and
  .NET refused to load them; MicRack now clears that mark from its own files when it starts.

## v0.1.0

First release.

- Live effect chain for your microphone, sent to a virtual mic (VB-CABLE) that Discord, Zoom or OBS can use
- Built-in effects: AI noise remover (RNNoise) with voice gate, noise gate, 6-band parametric EQ with presets,
  compressor, de-esser, pitch & formant shifter, limiter
- Load your own VST3 effects, with their main controls in the rack and their own window on demand
- Guided virtual mic setup that detects the cable and connects it for you
- Saved racks, drag-to-reorder modules, headphone monitoring, live level and gain-reduction meters
