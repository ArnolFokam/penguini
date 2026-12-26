"""Screen capture and input through GNOME's own remote desktop interfaces.

All coordinates here are native pixels of one monitor. This is the only file
that knows about GNOME, so another backend can replace it.
"""
import os
import select
import threading
import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

RD = "org.gnome.Mutter.RemoteDesktop"
SC = "org.gnome.Mutter.ScreenCast"
# What apps ask for when they paste plain text, best first.
TEXT_TYPES = ["text/plain;charset=utf-8", "UTF8_STRING", "text/plain"]
BUTTONS = {"left": 0x110, "right": 0x111, "middle": 0x112}
KEYSYMS = {
    "enter": 0xFF0D, "return": 0xFF0D, "tab": 0xFF09, "escape": 0xFF1B,
    "esc": 0xFF1B, "backspace": 0xFF08, "delete": 0xFFFF, "space": 0x20,
    "up": 0xFF52, "down": 0xFF54, "left": 0xFF51, "right": 0xFF53,
    "home": 0xFF50, "end": 0xFF57, "pageup": 0xFF55, "pagedown": 0xFF56,
    "shift": 0xFFE1, "ctrl": 0xFFE3, "alt": 0xFFE9, "super": 0xFFEB,
    **{f"f{n}": 0xFFBD + n for n in range(1, 13)},
}


def keysym(name):
    if name.lower() in KEYSYMS:
        return KEYSYMS[name.lower()]
    if len(name) != 1:
        raise ValueError(f"unknown key: {name!r}")
    if name == "\n":
        return KEYSYMS["enter"]
    if name == "\t":
        return KEYSYMS["tab"]
    code = ord(name)
    return code if code < 0x100 else 0x01000000 + code


class Desktop:
    def __init__(self, on_closed=lambda: None):
        Gst.init(None)
        self._bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self._loop = GLib.MainLoop()
        self._frames = {}
        self._pipelines = []

        session = self._call(RD, "/org/gnome/Mutter/RemoteDesktop", RD,
                             "CreateSession")[0]
        self._session = session
        session_id = self._call(
            RD, session, "org.freedesktop.DBus.Properties", "Get",
            GLib.Variant("(ss)", (RD + ".Session", "SessionId")))[0]
        cast = self._call(
            SC, "/org/gnome/Mutter/ScreenCast", SC, "CreateSession",
            GLib.Variant("(a{sv})", ({
                "remote-desktop-session-id": GLib.Variant("s", session_id)},)))[0]

        self.monitors = []
        nodes = {}
        for connector, origin in self._connectors():
            stream = self._call(
                SC, cast, SC + ".Session", "RecordMonitor",
                GLib.Variant("(sa{sv})", (connector, {
                    "cursor-mode": GLib.Variant("u", 1)})))[0]
            self.monitors.append(
                {"name": connector, "stream": stream, "origin": origin})
            self._bus.signal_subscribe(
                SC, SC + ".Stream", "PipeWireStreamAdded", stream, None,
                Gio.DBusSignalFlags.NONE,
                lambda _c, _s, path, _i, _n, args, key=stream:
                    nodes.__setitem__(key, args[0]))
        self._bus.signal_subscribe(
            RD, RD + ".Session", "Closed", session, None,
            Gio.DBusSignalFlags.NONE, lambda *_: on_closed())
        self._offers = {}  # what we put on the clipboard: type -> bytes
        self._offered_types = []  # what the clipboard's owner offers
        self.fetched = threading.Event()  # an app has taken what we offer
        self._owns_clipboard = threading.Event()
        self._clipboard_on = False
        for signal, handler in (("SelectionOwnerChanged", self._owner_changed),
                                ("SelectionTransfer", self._transfer)):
            self._bus.signal_subscribe(
                RD, RD + ".Session", signal, session, None,
                Gio.DBusSignalFlags.NONE, handler)
        threading.Thread(target=self._loop.run, daemon=True).start()
        self._call(RD, session, RD + ".Session", "Start")

        self._wait(lambda: len(nodes) == len(self.monitors), "screen streams")
        for index, monitor in enumerate(self.monitors):
            self._capture(index, nodes[monitor["stream"]])
        self._wait(lambda: len(self._frames) == len(self.monitors), "frames")

    def _call(self, name, path, interface, method, args=None):
        return self._bus.call_sync(
            name, path, interface, method, args, None,
            Gio.DBusCallFlags.NONE, 10000, None).unpack()

    def _connectors(self):
        name = "org.gnome.Mutter.DisplayConfig"
        state = self._call(name, "/org/gnome/Mutter/DisplayConfig", name,
                           "GetCurrentState")
        # Logical monitors, primary first: (x, y, scale, transform, primary, ...)
        logical = sorted(state[2], key=lambda m: not m[4])
        return [(spec[0], monitor[:2])
                for monitor in logical for spec in monitor[5]]

    @staticmethod
    def _wait(done, what):
        deadline = time.monotonic() + 10
        while not done():
            if time.monotonic() > deadline:
                raise RuntimeError(f"timed out waiting for {what}")
            time.sleep(0.05)

    def _capture(self, index, node):
        pipeline = Gst.parse_launch(
            f"pipewiresrc path={node} always-copy=true ! videoconvert ! "
            "video/x-raw,format=RGB ! appsink name=sink emit-signals=true "
            "max-buffers=1 drop=true sync=false")

        def on_sample(sink):
            sample = sink.emit("pull-sample")
            caps = sample.get_caps().get_structure(0)
            buffer = sample.get_buffer()
            data = buffer.extract_dup(0, buffer.get_size())
            self._frames[index] = (
                caps.get_value("width"), caps.get_value("height"), data)
            return Gst.FlowReturn.OK

        pipeline.get_by_name("sink").connect("new-sample", on_sample)
        pipeline.set_state(Gst.State.PLAYING)
        self._pipelines.append(pipeline)

    def frame(self, monitor):
        """Latest picture as (width, height, RGB bytes)."""
        return self._frames[monitor]

    def _notify(self, method, signature, *args):
        self._call(RD, self._session, RD + ".Session", method,
                   GLib.Variant(signature, args))

    def move(self, monitor, x, y):
        self._notify("NotifyPointerMotionAbsolute", "(sdd)",
                     self.monitors[monitor]["stream"], float(x), float(y))

    def button(self, name, down):
        self._notify("NotifyPointerButton", "(ib)", BUTTONS[name], down)

    def scroll(self, direction, clicks):
        axis = 0 if direction in ("up", "down") else 1
        step = -1 if direction in ("up", "left") else 1
        for _ in range(clicks):
            self._notify("NotifyPointerAxisDiscrete", "(ui)", axis, step)
            time.sleep(0.02)

    def key(self, sym, down):
        self._notify("NotifyKeyboardKeysym", "(ub)", sym, down)

    def chord(self, combo):
        """Press a key or a combination such as 'ctrl+l'."""
        syms = [keysym(part) for part in (
            [combo] if combo == "+" else combo.split("+"))]
        pressed = []
        try:
            for sym in syms:
                self.key(sym, True)
                pressed.append(sym)
                time.sleep(0.02)
        finally:
            for sym in reversed(pressed):
                self.key(sym, False)

    # The clipboard goes through the session too: unlike wl-copy on GNOME, it
    # needs no window of its own, so keyboard focus stays where it is.

    def _enable_clipboard(self):
        if not self._clipboard_on:
            self._notify("EnableClipboard", "(a{sv})", {})
            self._clipboard_on = True
            time.sleep(0.2)  # to hear who owns it now

    def _owner_changed(self, _c, _s, _path, _i, _n, args):
        owner = args.unpack()[0]
        if "mime-types" in owner:
            self._offered_types = list(owner["mime-types"][0])
        if owner.get("session-is-owner"):
            self._owns_clipboard.set()
        else:
            self._owns_clipboard.clear()

    def _fd(self, method, args):
        """Call a session method that hands back a file descriptor."""
        result, fds = self._bus.call_with_unix_fd_list_sync(
            RD, self._session, RD + ".Session", method, args, None,
            Gio.DBusCallFlags.NONE, 5000, None, None)
        fd = fds.get(result.unpack()[0])
        os.set_blocking(fd, True)
        return fd

    def _transfer(self, _c, _s, _path, _i, _n, args):
        """An app is pasting: hand it the text."""
        mime, serial = args.unpack()
        ok = False
        try:
            fd = self._fd("SelectionWrite", GLib.Variant("(u)", (serial,)))
            with os.fdopen(fd, "wb") as out:
                out.write(self._offers[mime])
            ok = True
            self.fetched.set()
        finally:
            self._notify("SelectionWriteDone", "(ub)", serial, ok)

    def set_clipboard(self, text):
        self.offer({mime: text.encode() for mime in TEXT_TYPES})

    def offer(self, offers):
        """Put content on the clipboard, given as type -> bytes."""
        self._enable_clipboard()
        self._offers = offers
        self._notify("SetSelection", "(a{sv})",
                     {"mime-types": GLib.Variant("as", list(offers))})
        if not self._owns_clipboard.wait(2):
            raise RuntimeError("GNOME did not give us the clipboard")

    def save_clipboard(self, limit=50_000_000):
        """Everything on the clipboard (text, images, ...), to offer again."""
        self._enable_clipboard()
        if self._owns_clipboard.is_set():
            return dict(self._offers)
        saved, size = {}, 0
        for mime in self._offered_types:
            data = self._read(mime, limit - size)
            if data is not None:
                saved[mime] = data
                size += len(data)
        # GNOME cannot be made empty again, so empty text stands in for that.
        return saved or {mime: b"" for mime in TEXT_TYPES}

    def get_clipboard(self, limit=1_000_000):
        """The clipboard's text, or "" if it holds none."""
        self._enable_clipboard()
        owned = self._owns_clipboard.is_set()
        for mime in TEXT_TYPES:
            data = self._offers.get(mime) if owned else self._read(mime, limit)
            if data:
                return data.decode(errors="replace")
        return ""

    def _read(self, mime, limit):
        """Another owner's content of one type; None if it has none."""
        try:
            fd = self._fd("SelectionRead", GLib.Variant("(s)", (mime,)))
        except GLib.Error:
            return None  # not offered in this form
        data, deadline = b"", time.monotonic() + 5
        try:
            while True:
                wait = max(0, deadline - time.monotonic())
                if not select.select([fd], [], [], wait)[0]:
                    raise RuntimeError("the clipboard's owner did not answer")
                chunk = os.read(fd, 65536)
                if not chunk:
                    return data
                data += chunk
                if len(data) > limit:
                    return None  # too big to hold: leave it out, not cut off
        finally:
            os.close(fd)

    def type(self, text):
        for char in text:
            if char.isascii():
                self.chord(char)
            else:
                # GNOME silently drops keys that are not in the keyboard
                # layout, so enter the code point with Ctrl+Shift+U instead.
                self.chord("ctrl+shift+u")
                for digit in f"{ord(char):x}":
                    self.chord(digit)
                self.chord("space")
            time.sleep(0.01)
