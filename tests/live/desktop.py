"""Check the driver against the real desktop (moves the pointer and types).

Opens a test window on each monitor. It only clicks after it has seen the
pointer arrive over that window, and only types once the window has focus.

Run: /usr/bin/python3 tests/live/desktop.py
"""
import json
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

TEXT = "Hello, World! a+b=c @#é"
GHOST = ROOT / "build/ubuntu-22.04/penguini-ghost"

desktop = Desktop()
ghost = subprocess.Popen([str(GHOST)], stdin=subprocess.PIPE, text=True)
failures = 0


def desktop_scale():
    """The scale XWayland applications are drawn at."""
    out = subprocess.run(["xrdb", "-query"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if line.startswith("Xft.dpi:"):
            return max(1, round(int(line.split()[-1]) / 96))
    return 1


def run(*command):
    return subprocess.run(command, capture_output=True, text=True).stdout


def ghost_window(pid):
    """This test's ghost, not that of a Penguini that is also running."""
    for line in run("xwininfo", "-root", "-tree").splitlines():
        if '"Penguini ghost"' in line:
            window = line.split()[0]
            if run("xprop", "-id", window, "_NET_WM_PID").split()[-1] == str(pid):
                return run("xwininfo", "-id", window)
    return ""


for index, monitor in enumerate(desktop.monitors):
    width, height, data = desktop.frame(index)
    print(f"monitor {index} {monitor['name']}: {width}x{height}, "
          f"{'picture ok' if any(data) else 'BLACK picture'}")

    # Hide the other windows (Super+D), so the test window cannot open behind.
    desktop.chord("super+d")
    time.sleep(1)
    child = subprocess.Popen(
        [sys.executable, str(HERE / "window.py"), str(width), str(height)],
        stdout=subprocess.PIPE, text=True, env={**os.environ, "GDK_BACKEND": "x11"})
    events = queue.Queue()
    threading.Thread(target=lambda out=child.stdout, q=events: [
        q.put(json.loads(line)) for line in out], daemon=True).start()
    state = {}

    def collect(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            try:
                state.update(events.get(timeout=0.05))
            except queue.Empty:
                pass

    try:
        collect(2)
        hit = True
        for x, y in ((width * 0.3, height * 0.5), (width * 0.7, height * 0.5)):
            state.pop("at", None)
            desktop.move(index, x, y)
            collect(0.7)
            at = state.get("at")
            print(f"  moved to ({x:.0f}, {y:.0f}) -> window saw {at}")
            hit &= bool(at) and abs(at[0] - x) < 4 and abs(at[1] - y) < 4
        if not hit:
            print(f"  window size {state.get('size')}")
            print("  FAIL: pointer did not arrive where asked; not clicking")
            failures += 1
            continue
        # Send the phantom cursor to the point about to be clicked.
        left, top = monitor["origin"]
        spot = (int(left + width * 0.7), int(top + height * 0.5))
        ghost.stdin.write(f"{spot[0]} {spot[1]}\n")
        ghost.stdin.flush()
        collect(0.8)
        info = ghost_window(ghost.pid)
        shown = [int(line.split()[-1]) for line in info.splitlines()
                 if "Absolute upper-left" in line]
        scale = desktop_scale()
        tip = tuple(value - 2 * scale for value in shown)
        print(f"  ghost tip at {tip}, wanted {spot}")
        failures += not (len(tip) == 2 and abs(tip[0] - spot[0]) <= 2
                         and abs(tip[1] - spot[1]) <= 2)
        desktop.button("left", True)
        desktop.button("left", False)
        collect(0.7)
        if not state.get("clicked"):
            print("  FAIL: the click did not reach the window")
            failures += 1
            continue
        if not state.get("active"):
            print("  FAIL: window not focused; not typing")
            failures += 1
            continue
        desktop.type(TEXT)
        collect(1)
        ok = state.get("text") == TEXT
        print(f"  typed: {state.get('text')!r} {'ok' if ok else 'FAIL'}")
        failures += not ok
    finally:
        child.kill()
        child.wait()
        time.sleep(0.5)
        desktop.chord("super+d")  # bring the windows back
        time.sleep(0.5)

ghost.stdin.close()
ghost.wait(timeout=5)
sys.exit(1 if failures else 0)
