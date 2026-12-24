#!/usr/bin/python3
"""Stand-in for the prompt box, for an end-to-end test with a real session.

Run: PENGUINI_BOX=$PWD/tests/live/fake_box.py ./penguini
It sends requests, and presses the real stop shortcut during the second one.
"""
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def request(text):
    print(f"request {text}", flush=True)


def reply():
    """Read what the box is sent until the request is over."""
    for line in sys.stdin:
        print(f"box got: {line.rstrip()}", file=sys.stderr, flush=True)
        if line == "idle\n":
            return


request("The code word is heron. Take one screenshot of monitor 0, "
        "then reply with only the word OK.")
reply()
request("Call the wait tool with 10 seconds, six times in a row.")
time.sleep(12)
subprocess.run(
    [ROOT / ".venv/bin/python", "-c",
     "from mutter import Desktop; Desktop().chord('super+shift+escape')"],
    cwd=ROOT / "agent", check=True)
reply()
request("Without using any tool, reply with only the code word.")
reply()
