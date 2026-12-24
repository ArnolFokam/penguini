"""Screen capture and input through GNOME's own remote desktop interfaces.

All coordinates here are native pixels of one monitor. This is the only file
that knows about GNOME, so another backend can replace it.
"""
import threading
import time

import gi

gi.require_version("Gst", "1.0")
from gi.repository import Gio, GLib, Gst  # noqa: E402

RD = "org.gnome.Mutter.RemoteDesktop"
SC = "org.gnome.Mutter.ScreenCast"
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
