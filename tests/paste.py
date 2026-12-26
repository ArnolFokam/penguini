#!/usr/bin/env python3
"""The driver's text tools, with stand-ins for the desktop and libraries."""
import os
import sys
import types
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))


class Fetched:
    """Whether an app took the pasted text."""

    def __init__(self):
        self.happens = True

    def clear(self):
        pass

    def wait(self, seconds):
        return self.happens


class Desktop:
    def __init__(self, on_closed):
        self.log, self.broken, self.fetched = [], False, Fetched()

    def save_clipboard(self):
        if self.broken:
            raise RuntimeError("no clipboard")
        return {"image/png": b"earlier"}

    def offer(self, saved):
        self.log.append(("restore", saved))

    def set_clipboard(self, text):
        if self.broken:
            raise RuntimeError("no clipboard")
        self.log.append(("copy", text))

    def get_clipboard(self):
        return "x" * 60_000

    def chord(self, keys):
        self.log.append(("keys", keys))

    def type(self, text):
        self.log.append(("type", text))


class Server:
    def __init__(self, name):
        pass

    def tool(self):
        return lambda function: function


for name, contents in {"mutter": {"Desktop": Desktop}, "PIL": {"Image": None},
                       "mcp": {}, "mcp.server": {},
                       "mcp.server.fastmcp": {"FastMCP": Server,
                                              "Image": None}}.items():
    sys.modules[name] = types.ModuleType(name)
    sys.modules[name].__dict__.update(contents)
import driver


def did(call, *args, **kwargs):
    driver.desktop.log.clear()
    call(*args, **kwargs)
    return driver.desktop.log


back = ("restore", {"image/png": b"earlier"})
long = "line one\nline two ".ljust(300, "é")
assert did(driver.type_text, "short") == [("type", "short")]
assert did(driver.type_text, long) == [("copy", long), ("keys", "ctrl+v"), back]
assert did(driver.type_text, long + "\n", terminal=True) == [
    ("copy", long), ("keys", "ctrl+shift+v"), back, ("keys", "enter")]

# Nobody took the text: keep it there, do not press Enter, and say so.
driver.desktop.fetched.happens = False
assert did(driver.type_text, long + "\n") == [("copy", long), ("keys", "ctrl+v")]
assert "may not have been pasted" in driver.paste("a")
driver.desktop.fetched.happens = True
assert did(driver.paste, "a\r\nb")[0] == ("copy", "a\nb")
assert did(driver.paste, "a", keys="shift+Insert")[1] == ("keys", "shift+Insert")
assert driver.read_clipboard().endswith("[cut off here]")

driver.desktop.get_clipboard = lambda: "a\r\nb"
assert driver.read_clipboard() == "a\nb"

driver.desktop.broken = True


def gone():
    raise RuntimeError("no clipboard")


driver.desktop.get_clipboard = gone
driver.time.sleep = lambda seconds: None
ran = []


def run(command, input=None, **kwargs):
    ran.append((command[0], input))
    return types.SimpleNamespace(stdout=b"earlier")


driver.subprocess.run = run
driver.shutil.which = lambda name: name  # everything "installed"
assert did(driver.paste, "new") == [("keys", "ctrl+v")]
assert ran == [("xclip", None), ("xclip", b"new"), ("xclip", b"earlier")], ran

driver.shutil.which = lambda name: None  # no xclip either
assert did(driver.type_text, long) == [("type", long)]
print("PASS")
