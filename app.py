"""MicRack - live effects for your microphone.

Run:  .venv\\Scripts\\pythonw.exe app.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

HERE = os.path.dirname(os.path.abspath(__file__))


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
        main()
