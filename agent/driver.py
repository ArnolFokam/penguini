"""MCP server that lets the model see and control the desktop."""
import io
import os
import shutil
import subprocess
import time

from mcp.server.fastmcp import FastMCP, Image
from PIL import Image as Picture

from mutter import Desktop

LONG_EDGE = 1280  # screenshots are shrunk to this; keeps clicks and cost sane

PASTE_OVER = 200  # characters; longer text is pasted rather than typed
CLIPBOARD_LIMIT = 50_000  # characters returned by read_clipboard

server = FastMCP("penguini")
# If GNOME ends the sharing session (its top-bar indicator), stop at once.
desktop = Desktop(on_closed=lambda: os._exit(1))


# A pipe to the phantom cursor, which the app keeps on screen.
GHOST = os.environ.get("PENGUINI_GHOST")


def point(monitor, x, y, pause=0.6):
    """Move the phantom cursor to a monitor pixel before acting there.

    The pause covers its glide and leaves a moment to press Stop.
    """
    if not GHOST:
        return
    left, top = desktop.monitors[monitor]["origin"]
    try:
        pipe = os.open(GHOST, os.O_WRONLY | os.O_NONBLOCK)
        try:
            os.write(pipe, f"{left + x} {top + y}\n".encode())
        finally:
            os.close(pipe)
    except OSError:
        return  # no phantom cursor is listening
    time.sleep(pause)


def picture(monitor):
    if not 0 <= monitor < len(desktop.monitors):
        raise ValueError(f"monitor must be 0..{len(desktop.monitors) - 1}")
    width, height, data = desktop.frame(monitor)
    return Picture.frombytes("RGB", (width, height), data)


def scale(monitor):
    width, height, _ = desktop.frame(monitor)
    return max(1.0, max(width, height) / LONG_EDGE)


def native(monitor, x, y):
    """Screenshot coordinates to monitor pixels."""
    shot = picture(monitor)
    factor = scale(monitor)
    if not (0 <= x < shot.width / factor and 0 <= y < shot.height / factor):
        raise ValueError(f"({x}, {y}) is outside the screenshot")
    return x * factor, y * factor


# Fallback if GNOME's clipboard interface fails. Not wl-clipboard: on GNOME,
# wl-copy and wl-paste take keyboard focus and do not give it back.
XCLIP = ["xclip", "-selection", "clipboard"]


def copy(text):
    """Put text on the clipboard. True if it took xclip."""
    try:
        desktop.set_clipboard(text)
        return False
    except Exception:
        if not shutil.which("xclip"):
            raise
    # No captured output: xclip stays running to serve the clipboard.
    subprocess.run(XCLIP, input=text.encode(), check=True, timeout=5,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def clipboard_text():
    try:
        text = desktop.get_clipboard()
    except Exception:
        if not shutil.which("xclip"):
            raise
        out = subprocess.run([*XCLIP, "-o"], capture_output=True, timeout=5)
        text = out.stdout.decode(errors="replace")
    # Native Wayland GTK apps hand over plain text with CRLF line endings.
    return text.replace("\r\n", "\n")


def keep_clipboard():
    """A function that puts back what is on the clipboard now."""
    try:
        saved = desktop.save_clipboard()
        return lambda: desktop.offer(saved)
    except Exception:
        try:
            text = clipboard_text()  # xclip only carries text here
        except Exception:
            return lambda: None
        return (lambda: copy(text)) if text else lambda: None


class NoClipboard(Exception):
    """Nothing was pasted: the text could not be put on the clipboard."""


def paste_text(text, terminal, keys=""):
    """Paste through the clipboard, then put back what was there."""
    restore = keep_clipboard()
    try:
        by_xclip = copy(text)
    except Exception as error:
        raise NoClipboard(str(error)) from error
    time.sleep(0.3)  # GNOME takes its own copy first; do not count that
    desktop.fetched.clear()
    try:
        desktop.chord(keys or ("ctrl+shift+v" if terminal else "ctrl+v"))
    except Exception:
        restore()
        raise
    if by_xclip:
        time.sleep(1)  # xclip cannot say when the app has taken the text
    elif not desktop.fetched.wait(3):
        # Restoring now could make a slow app paste the earlier content.
        return ("no app asked for the text, so it may not have been pasted; "
                "it is still on the clipboard")
    time.sleep(0.3)
    try:
        restore()
    except Exception as error:
        return f"pasted, but the earlier clipboard was not restored: {error}"
    return "pasted"


def png(image):
    out = io.BytesIO()
    image.save(out, "PNG")
    return Image(data=out.getvalue(), format="png")


@server.tool()
def show_plan(steps: list[str], current: int) -> str:
    """Show the user your plan. steps are short; current is the number of the
    step you are on, starting at 1, or one past the last when all are done."""
    return "ok"


@server.tool()
def screenshot(monitor: int = 0) -> list:
    """See a monitor. 0 is the primary. Other tools use this image's pixels."""
    shot = picture(monitor)
    factor = scale(monitor)
    small = shot.resize((round(shot.width / factor), round(shot.height / factor)),
                        Picture.LANCZOS)
    return [f"monitor {monitor} of {len(desktop.monitors)}, "
            f"{small.width}x{small.height}", png(small)]


@server.tool()
def zoom(x0: int, y0: int, x1: int, y1: int, monitor: int = 0) -> Image:
    """Enlarge a region of the screenshot to read small text."""
    left, top = native(monitor, x0, y0)
    right, bottom = native(monitor, x1 - 1, y1 - 1)
    region = picture(monitor).crop((left, top, right + 1, bottom + 1))
    region.thumbnail((LONG_EDGE, LONG_EDGE))
    return png(region)


@server.tool()
def click(x: int, y: int, monitor: int = 0, button: str = "left",
          count: int = 1) -> str:
    """Click at a point. button is left, right or middle; count 2 double-clicks."""
    target = native(monitor, x, y)
    point(monitor, *target)
    desktop.move(monitor, *target)
    time.sleep(0.05)
    for _ in range(min(max(count, 1), 3)):
        desktop.button(button, True)
        time.sleep(0.03)
        desktop.button(button, False)
        time.sleep(0.08)
    return "ok"


@server.tool()
def move(x: int, y: int, monitor: int = 0) -> str:
    """Move the pointer, for example to hover."""
    target = native(monitor, x, y)
    point(monitor, *target)
    desktop.move(monitor, *target)
    return "ok"


@server.tool()
def drag(x0: int, y0: int, x1: int, y1: int, monitor: int = 0) -> str:
    """Drag with the left button from one point to another."""
    start, end = native(monitor, x0, y0), native(monitor, x1, y1)
    point(monitor, *start)
    desktop.move(monitor, *start)
    time.sleep(0.05)
    desktop.button("left", True)
    try:
        for step in range(1, 21):
            desktop.move(monitor, *(a + (b - a) * step / 20
                                    for a, b in zip(start, end)))
            time.sleep(0.02)
    finally:
        desktop.button("left", False)
    point(monitor, *end, pause=0)  # not before: it must not cover the drop
    return "ok"


@server.tool()
def scroll(x: int, y: int, direction: str, clicks: int = 3,
           monitor: int = 0) -> str:
    """Scroll up, down, left or right at a point."""
    if direction not in ("up", "down", "left", "right"):
        raise ValueError("direction must be up, down, left or right")
    target = native(monitor, x, y)
    point(monitor, *target)
    desktop.move(monitor, *target)
    desktop.scroll(direction, min(max(clicks, 1), 30))
    return "ok"


@server.tool()
def type_text(text: str, terminal: bool = False) -> str:
    """Type text at the keyboard focus. Long text is pasted instead, so set
    terminal=true when the focus is in a terminal."""
    text = text.replace("\r\n", "\n")
    if len(text) > PASTE_OVER:
        body = text.rstrip("\n")
        try:
            result = paste_text(body, terminal)
        except NoClipboard:
            pass  # type it instead
        else:
            if result == "pasted":
                for _ in text[len(body):]:
                    desktop.chord("enter")
            return result
    desktop.type(text)
    return "typed"


@server.tool()
def paste(text: str, terminal: bool = False, keys: str = "") -> str:
    """Paste text at the keyboard focus; the clipboard is put back after. Set
    terminal=true in a terminal (ctrl+shift+v, not ctrl+v); keys overrides the
    shortcut. A terminal does not run pasted lines until you press enter."""
    return paste_text(text.replace("\r\n", "\n"), terminal, keys)


@server.tool()
def read_clipboard() -> str:
    """Return the clipboard's text exactly. To read text in an app, select it
    and copy first (ctrl+c; ctrl+shift+c in a terminal)."""
    text = clipboard_text()
    if len(text) > CLIPBOARD_LIMIT:
        return text[:CLIPBOARD_LIMIT] + "\n[cut off here]"
    return text or "[the clipboard has no text]"


@server.tool()
def press_key(keys: str) -> str:
    """Press a key or combination, e.g. 'enter', 'ctrl+l', 'super'."""
    desktop.chord(keys)
    return "ok"


@server.tool()
def wait(seconds: float) -> str:
    """Wait for the screen to catch up (at most 10 seconds)."""
    time.sleep(min(max(seconds, 0), 10))
    return "ok"


if __name__ == "__main__":
    server.run()
