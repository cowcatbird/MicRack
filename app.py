"""MicRack - live effects for your microphone.

Run:  .venv\\Scripts\\pythonw.exe app.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))


def unblock_bundle():
    """Clear Windows' "downloaded from the internet" mark from our own DLLs.

    Files unzipped from a browser download inherit that mark, and .NET then
    refuses to load pywebview's DLLs, so the window never opens.
    """
    if not getattr(sys, "frozen", False) or os.name != "nt":
        return
    for dirpath, _, files in os.walk(os.path.dirname(sys.executable)):
        for f in files:
            if f.lower().endswith((".dll", ".exe", ".pyd")):
                try:
                    os.remove(os.path.join(dirpath, f) + ":Zone.Identifier")
                except OSError:
                    pass


def show_error(text):
    import ctypes
    ctypes.windll.user32.MessageBoxW(None, text, "MicRack can't start", 0x10)


def main():
    import webview
    from micrack import __version__
    from micrack.api import Api

    api = Api()
    window = webview.create_window(
        f"MicRack {__version__}", os.path.join(HERE, "ui", "index.html"), js_api=api,
        width=1120, height=860, min_size=(760, 560), background_color="#D9DDE1")
    api._window = window
    window.events.closing += api._shutdown
    if os.environ.get("MICRACK_DEBUG_PORT"):   # lets dev tools inspect the UI
        webview.settings["REMOTE_DEBUGGING_PORT"] = int(os.environ["MICRACK_DEBUG_PORT"])
    webview.start(debug="--debug" in sys.argv)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "--vst-editor":
        # The packaged exe re-launches itself in this mode to show a plugin's window.
        from micrack.vst_editor import main as editor_main
        editor_main(sys.argv[2])
    else:
        unblock_bundle()
        try:
            main()
        except RuntimeError as e:
            if "Python.Runtime" not in str(e):
                raise
            show_error(
                "Windows blocked some of MicRack's files because they came from a download.\n\n"
                "Move the MicRack folder somewhere you can write to (like Documents), or right-click "
                "the downloaded zip, choose Properties, tick Unblock, and unzip it again.")
