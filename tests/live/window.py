"""Fullscreen window for desktop.py; reports what reaches it on stdout."""
import json
import sys
import warnings

import gi

warnings.simplefilter("ignore")
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk  # noqa: E402

width, height = int(sys.argv[1]), int(sys.argv[2])


def say(**message):
    print(json.dumps(message), flush=True)


window = Gtk.Window(title="Penguini driver test")
entry = Gtk.Entry()
window.add(entry)
scale = window.get_scale_factor()

display = Gdk.Display.get_default()
for number in range(display.get_n_monitors()):
    monitor = display.get_monitor(number)
    area, factor = monitor.get_geometry(), monitor.get_scale_factor()
    if (area.width * factor, area.height * factor) == (width, height):
        window.fullscreen_on_monitor(Gdk.Screen.get_default(), number)
        break


def motion(_widget, event):
    # Relative to the fullscreen window, so also to the monitor.
    factor = window.get_scale_factor()
    # The text field has its own surface inside the window; add its offset.
    x, y, surface = event.x, event.y, event.window
    while surface != window.get_window():
        left, top = surface.get_position()
        x, y, surface = x + left, y + top, surface.get_parent()
    say(at=[x * factor, y * factor])


def pressed(*_):
    say(clicked=True)
    return False


entry.connect("button-press-event", pressed)
entry.add_events(Gdk.EventMask.POINTER_MOTION_MASK)
entry.connect("motion-notify-event", motion)
window.connect("notify::is-active", lambda *_: say(active=window.is_active()))
entry.connect("changed", lambda *_: say(text=entry.get_text()))
window.connect("size-allocate", lambda _, a: say(
    size=[a.width * window.get_scale_factor(),
          a.height * window.get_scale_factor()]))
window.show_all()
window.present()
Gtk.main()
