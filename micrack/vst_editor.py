"""Helper process: shows a VST3 plugin's own window.

Receives the plugin state on stdin, streams changed state back on stdout while
the window is open, so the copy running in the rack follows along live.
"""
import base64
import sys
import threading
import time

import pedalboard


def main(path):
    plugin = pedalboard.load_plugin(path)
    first = sys.stdin.readline().strip()
    if first:
        plugin.raw_state = base64.b64decode(first)
    last = plugin.raw_state
    closed = threading.Event()

    def watch():
        nonlocal last
        while not closed.wait(0.25):
            try:
                now = plugin.raw_state
            except Exception:
                continue
            if now != last:
                last = now
                print(base64.b64encode(now).decode(), flush=True)

    threading.Thread(target=watch, daemon=True).start()
    plugin.show_editor()
    closed.set()
    time.sleep(0.05)
    print(base64.b64encode(plugin.raw_state).decode(), flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
