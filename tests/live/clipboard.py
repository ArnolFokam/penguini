"""Check paste, type_text and read_clipboard on the real desktop.

Opens a window with a text box, or a terminal, and sends keys to it. It
replaces the clipboard, and puts the earlier content back at the end.

Run: .venv/bin/python tests/live/clipboard.py [window|terminal] [--helpers]
--helpers turns GNOME's clipboard off, so the xclip on PATH is used.
"""
import io
import os
import subprocess
import sys
import tempfile
import termios
import threading
import time
import tty
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEXT = "line one\nline two\n\ttabbed é ✓ $HOME `x` 'q'\n" + "word " * 400
NONCE = "pgq7"
failures = 0


def check(name, ok):
    global failures
    failures += not ok
    print(f"{name}: {'ok' if ok else 'FAIL'}", flush=True)


def child_window():
    """Report focus and the text box's contents."""
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import GLib, Gtk

    view = Gtk.TextView()
    top = Gtk.Window(title="Penguini clipboard test")
    top.set_default_size(600, 400)
    top.add(view)
    top.fullscreen()  # so that a click in the middle of a screen lands on it
    top.show_all()
    top.present()

    def report():
        buffer = view.get_buffer()
        text = buffer.get_text(*buffer.get_bounds(), False)
        print(int(top.is_active()), text.encode().hex(), flush=True)
        return True

    GLib.timeout_add(100, report)
    Gtk.main()


def child_shell(folder):
    """In the terminal: wait to see the probe was typed here, then run bash."""
    before = termios.tcgetattr(0)
    tty.setraw(0)
    seen = b""
    while NONCE.encode() not in seen:
        seen += os.read(0, 100)
    termios.tcsetattr(0, termios.TCSADRAIN, before)
    Path(folder, "ready").touch()
    os.execvp("bash", ["bash", "--norc", "--noprofile"])


def click_middle(desktop):
    """Focus the full-screen window: GNOME may not do so for a new one."""
    width, height, _ = desktop.frame(0)
    desktop.move(0, width / 2, height / 2)
    time.sleep(0.3)
    desktop.button("left", True)
    desktop.button("left", False)


def window_test(driver, other, earlier):
    # GNOME opens a new window on the pointer's monitor.
    width, height, _ = driver.desktop.frame(0)
    driver.desktop.move(0, width / 2, height / 2)
    time.sleep(0.3)
    child = subprocess.Popen([sys.executable, __file__, "child-window"],
                             stdout=subprocess.PIPE, text=True)
    state = [False, ""]

    def follow():
        for line in child.stdout:
            active, _, data = line.rstrip("\n").partition(" ")
            state[:] = active == "1", bytes.fromhex(data).decode()

    def focused():
        time.sleep(0.5)
        if not state[0]:
            where = sys._getframe(1)
            sys.exit("FAIL: the test window lost or never had focus; stopping "
                     f"(before line {where.f_lineno}, {failures} failures so far)")

    def clear():
        focused()
        driver.press_key("ctrl+a")
        driver.press_key("delete")

    threading.Thread(target=follow, daemon=True).start()
    try:
        time.sleep(1.5)
        click_middle(driver.desktop)
        for name, offers in earlier.items():
            clear()
            other.offer(offers)
            time.sleep(0.5)
            result = driver.paste(TEXT)
            focused()
            check(f"paste ({result})", state[1] == TEXT)
            time.sleep(0.5)
            now = other.save_clipboard()
            check(f"{name} on the clipboard is put back",
                  all(now.get(k) == v for k, v in offers.items()))

        clear()
        other.offer(next(iter(earlier.values())))
        time.sleep(0.5)
        start = time.monotonic()
        result = driver.type_text(TEXT)
        took = time.monotonic() - start
        focused()
        check(f"long type_text ({result}, {took:.1f}s)", state[1] == TEXT)

        other.set_clipboard("something else")
        time.sleep(0.3)
        driver.press_key("ctrl+a")
        driver.press_key("ctrl+c")
        time.sleep(0.5)
        got = driver.read_clipboard()
        check(f"read_clipboard after copy ({len(got)} characters)", got == TEXT)
    finally:
        child.kill()


def terminal_test(driver, other, earlier):
    with tempfile.TemporaryDirectory() as folder:
        a, b, c = (Path(folder, n) for n in "abc")
        subprocess.run(["gnome-terminal", "--full-screen", "--", sys.executable,
                        str(Path(__file__).resolve()), "child-shell", folder],
                       check=True)
        time.sleep(2.5)
        click_middle(driver.desktop)
        time.sleep(0.5)
        driver.desktop.type(NONCE)  # no Enter: harmless wherever it lands
        time.sleep(1.5)
        if not Path(folder, "ready").exists():
            sys.exit("FAIL: the new terminal did not have focus; stopping")
        name, offers = next(iter(earlier.items()))
        other.offer(offers)
        time.sleep(0.5)

        result = driver.paste(f"echo one > {a}\necho two > {b}", terminal=True)
        time.sleep(1)
        check(f"ctrl+shift+v paste ({result}) runs nothing by itself",
              not a.exists() and not b.exists())
        driver.press_key("enter")
        time.sleep(1)
        check("Enter runs both pasted lines", a.exists() and b.exists()
              and (a.read_text(), b.read_text()) == ("one\n", "two\n"))
        now = other.save_clipboard()
        check(f"{name} on the clipboard is put back",
              all(now.get(k) == v for k, v in offers.items()))

        long = "x" * 300
        result = driver.type_text(f"echo {long} > {c}\n", terminal=True)
        time.sleep(1)
        check(f"long type_text in a terminal ({result}) runs on its newline",
              c.exists() and c.read_text() == long + "\n")
        driver.desktop.type("exit\n")
        time.sleep(1)


def main():
    sys.path.insert(0, str(ROOT / "agent"))
    import driver
    from PIL import Image

    real = driver.desktop
    other = type(real)()  # a second session: the owner the driver reads from
    saved = other.save_clipboard()
    helpers = "--helpers" in sys.argv
    if helpers:
        def off(*args):
            raise RuntimeError("GNOME clipboard turned off for this test")

        real.set_clipboard = real.get_clipboard = real.save_clipboard = off

    picture = io.BytesIO()
    Image.new("RGB", (8, 8), "orange").save(picture, "PNG")
    text = {"text/plain;charset=utf-8": "keep me ✓".encode()}
    earlier = {"earlier text": text}
    if not helpers:  # xclip only carries text here
        earlier["an earlier picture"] = {"image/png": picture.getvalue()}
    try:
        test = terminal_test if "terminal" in sys.argv else window_test
        # Hide the other windows (Super+D), so the test's cannot open behind.
        real.chord("super+d")
        time.sleep(1)
        test(driver, other, earlier)
    finally:
        real.chord("super+d")  # bring the windows back
        other.offer(saved)
        time.sleep(1)
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    if sys.argv[1:2] == ["child-window"]:
        child_window()
    elif sys.argv[1:2] == ["child-shell"]:
        child_shell(sys.argv[2])
    else:
        main()
