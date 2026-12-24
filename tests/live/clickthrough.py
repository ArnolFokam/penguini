"""Can a native Wayland window be clicked where the phantom cursor points?

Most apps are native Wayland. Clicks each spot of a fullscreen Wayland window
twice, without and then with the phantom cursor under the pointer. It moves the
real pointer, so keep your hands off while it runs.

Run: /usr/bin/python3 tests/live/clickthrough.py
"""
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "agent"))
from mutter import Desktop  # noqa: E402

GHOST = ROOT / "build/ubuntu-22.04/penguini-ghost"
WINDOW = """
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk
window = Gtk.Window()
window.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
window.connect("button-press-event", lambda *_: print("pressed", flush=True))
window.fullscreen()
window.show_all()
Gtk.main()
"""


desktop = Desktop()
# Hide the other windows (Super+D), so none can cover the test window.
desktop.chord("super+d")
time.sleep(1)
child = subprocess.Popen(
    ["/usr/bin/python3", "-c", WINDOW], stdout=subprocess.PIPE, text=True,
    env={**os.environ, "GDK_BACKEND": "wayland"})
presses = queue.Queue()
threading.Thread(target=lambda: [presses.put(line) for line in child.stdout],
                 daemon=True).start()


def click_reaches_window(monitor, x, y, moves):
    """Start elsewhere, approach (x, y) in this many moves, and click."""
    for step in range(moves, -1, -1):
        desktop.move(monitor, x - step * 150, y)
        time.sleep(0.4)
    while not presses.empty():
        presses.get()
    desktop.button("left", True)
    time.sleep(0.05)
    desktop.button("left", False)
    try:
        presses.get(timeout=1)
        return True
    except queue.Empty:
        return False


ghost = None
failures = 0
try:
    time.sleep(3)
    for index, monitor in enumerate(desktop.monitors):
        width, height, _ = desktop.frame(index)
        x, y = width * 0.6, height * 0.5
        if not click_reaches_window(index, x, y, 3):
            continue  # the window is on another monitor
        for with_ghost in (False, True):
            if with_ghost:
                ghost = subprocess.Popen([str(GHOST)], stdin=subprocess.PIPE,
                                         text=True)
                left, top = monitor["origin"]
                ghost.stdin.write(f"{int(left + x)} {int(top + y)}\n")
                ghost.stdin.flush()
                time.sleep(1)
            for moves in (1, 3):
                results = [click_reaches_window(index, x, y, moves)
                           for _ in range(3)]
                print(f"{monitor['name']}, ghost={with_ghost}, {moves} move(s): "
                      f"{sum(results)}/3 clicks arrived")
                failures += not all(results)
        break
    else:
        print("nothing checked: the window never received a click")
        failures += 1
finally:
    child.kill()
    if ghost:
        ghost.kill()
    time.sleep(0.5)
    desktop.chord("super+d")  # bring the windows back
sys.exit(1 if failures else 0)
