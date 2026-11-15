"""MicRack - live effects for your microphone.

Run:  .venv\\Scripts\\pythonw.exe app.py
"""
import os
import sys

import webview

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from micrack.api import Api  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    api = Api()
    window = webview.create_window(
        "MicRack", os.path.join(HERE, "ui", "index.html"), js_api=api,
        width=1120, height=860, min_size=(760, 560), background_color="#D9DDE1")
    api._window = window
    window.events.closing += api._shutdown
    webview.start(debug="--debug" in sys.argv)


if __name__ == "__main__":
    main()
