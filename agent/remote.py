"""MCP server that lets another agent give the running Penguini tasks.

Run it as `penguini mcp`. It opens the app if needed and only passes requests to
it, so the user sees each task in the box and can stop it.
"""
import json
import os
import socket
import subprocess
import sys
import time

from mcp.server.fastmcp import FastMCP

from penguini import MAX_WAIT, ROOT, STATE

APP = [sys.executable, str(ROOT / "agent/penguini.py")]
START_SECONDS = 20

server = FastMCP("penguini", instructions=(
    "Penguini operates this computer's desktop (screen, mouse, keyboard) for "
    "tasks no API or command can do. Give it one complete task in plain words. "
    "It takes seconds to minutes, on the user's real screen. It cannot send, "
    "delete, buy or enter passwords for you: only the user can allow that."))


def desktop_environment():
    """Ours, plus what a window needs if the MCP client did not pass it on."""
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    env.setdefault("DBUS_SESSION_BUS_ADDRESS",
                   f"unix:path={env['XDG_RUNTIME_DIR']}/bus")
    try:
        session = subprocess.run(
            ["systemctl", "--user", "show-environment"], env=env, check=True,
            capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return env
    wanted = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_CURRENT_DESKTOP")
    for line in session.splitlines():
        name, _, value = line.partition("=")
        if name in wanted:
            env.setdefault(name, value)
    return env


def connect():
    """A connection to the running app, or OSError."""
    connection = socket.socket(socket.AF_UNIX)
    try:
        connection.connect(str(STATE / "control.sock"))
    except OSError:
        connection.close()
        raise
    return connection


def start_app():
    """Open Penguini, to stay open after us, and connect to it."""
    STATE.mkdir(parents=True, exist_ok=True)
    log = STATE / "app.log"
    env = dict(desktop_environment(), PENGUINI_CLOSE_WHEN_DONE="1")
    with open(os.open(log, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600),
              "w") as out:
        app = subprocess.Popen(
            APP, env=env, cwd=STATE, start_new_session=True,
            stdin=subprocess.DEVNULL, stdout=out, stderr=out)
    deadline = time.monotonic() + START_SECONDS
    while time.monotonic() < deadline:
        try:
            return connect()
        except OSError:
            # Another copy may be starting up: give that one time too.
            if app.poll() is not None and "already running" not in log.read_text():
                break
            time.sleep(0.2)
    said = log.read_text().strip()[-500:]
    if "already running" in said:
        raise RuntimeError(
            "A Penguini without this interface is open. Ask the user to close "
            "it; the next task opens the right one.")
    raise RuntimeError(f"Could not open Penguini: {said or 'no answer'}")


def call(op, wait=0, **request):
    wait = min(max(wait, 0), MAX_WAIT)
    try:
        connection = connect()
    except OSError:
        if op != "run":  # there is no task to ask about
            raise RuntimeError("Penguini is not running.") from None
        connection = start_app()
    with connection:
        connection.settimeout(wait + 30)
        message = json.dumps({"op": op, "wait": wait, **request}) + "\n"
        connection.sendall(message.encode())
        with connection.makefile("rb") as replies:
            reply = json.loads(replies.readline() or b"{}")
    if not reply or "error" in reply:
        raise RuntimeError(reply.get("error", "Penguini closed"))
    return reply


@server.tool()
def run_task(task: str, wait_seconds: int = 50) -> dict:
    """Have Penguini do a task on the desktop, opening it if needed. Returns its id, state (running,
    done or stopped), reply and recent actions. "done" means it finished its
    turn: read the reply to see whether it succeeded or needs the user. If
    still running after wait_seconds, call task_status. A Penguini opened for
    you closes soon after you get the result."""
    return call("run", wait_seconds, task=task)


@server.tool()
def task_status(task_id: str, wait_seconds: int = 50) -> dict:
    """Wait up to wait_seconds for a task to end, and report on it."""
    return call("status", wait_seconds, id=task_id)


@server.tool()
def stop_task(task_id: str) -> dict:
    """Stop a task you started."""
    return call("stop", id=task_id)


if __name__ == "__main__":
    server.run()
