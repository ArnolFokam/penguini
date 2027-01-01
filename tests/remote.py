#!/usr/bin/env python3
"""Tasks from other agents, over the real socket, with a stand-in for Claude."""
import io
import json
import socket
import stat
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
import penguini

FAKE = """#!/usr/bin/env python3
import json, sys, time
from pathlib import Path
session = sys.argv[-1]
for line in sys.stdin:
    text = json.loads(line)["message"]["content"]
    with open(Path(__file__).with_name("seen"), "a") as seen:
        print(json.dumps([session, text]), file=seen)
    if "slow" in text:
        use = {"type": "tool_use", "name": "mcp__penguini__click", "input": {}}
        print(json.dumps({"type": "assistant",
                          "message": {"content": [use]}}), flush=True)
        time.sleep(60)
    reply = "did it"
    if text.endswith("ask for permission"):
        reply = "May I send it?\\nNEEDS USER"
    print(json.dumps({"type": "result", "result": reply}), flush=True)
"""


APP = """
import json, socket, sys, time
from pathlib import Path
time.sleep(0.5)
server = socket.socket(socket.AF_UNIX)
server.bind(sys.argv[1])
server.listen()
while True:
    connection, _ = server.accept()
    line = connection.makefile("rb").readline()
    if line:
        connection.sendall(b'{"id": "a", "state": "done"}\\n')
        break
"""


def opening_the_app():
    """The MCP server starts the app if it is not there."""
    class Server:
        def __init__(self, name, instructions):
            pass

        def tool(self):
            return lambda function: function

    for name in ("mcp", "mcp.server", "mcp.server.fastmcp"):
        sys.modules[name] = types.ModuleType(name)
    sys.modules["mcp.server.fastmcp"].FastMCP = Server
    import remote

    def refused(call, *args):
        try:
            call(*args)
        except RuntimeError as error:
            return str(error)
        raise AssertionError("no error")

    with tempfile.TemporaryDirectory() as folder:
        remote.STATE, remote.START_SECONDS = Path(folder), 5
        assert "not running" in refused(remote.task_status, "a")
        remote.APP = [sys.executable, "-c", APP, f"{folder}/control.sock"]
        assert remote.run_task("hello")["state"] == "done"
        Path(folder, "control.sock").unlink()
        remote.APP = [sys.executable, "-c", "raise SystemExit('Build first')"]
        assert "Build first" in refused(remote.run_task, "hello")
        remote.START_SECONDS = 1
        remote.APP = [sys.executable, "-c",
                      "raise SystemExit('Penguini is already running')"]
        assert "close it" in refused(remote.run_task, "hello")


def main():
    opening_the_app()
    with tempfile.TemporaryDirectory() as folder:
        fake = Path(folder, "claude")
        fake.write_text(FAKE)
        fake.chmod(0o755)
        penguini.STATE, penguini.find_claude = Path(folder), lambda: str(fake)
        penguini.log = lambda message: None
        box = types.SimpleNamespace(stdin=io.StringIO())
        agent = penguini.Agent(box)
        path = penguini.serve(agent)
        assert stat.S_IMODE(path.stat().st_mode) == 0o600

        def send(line):
            with socket.socket(socket.AF_UNIX) as connection:
                connection.settimeout(20)
                connection.connect(str(path))
                connection.sendall(line.encode() + b"\n")
                return json.loads(connection.makefile("rb").readline())

        def call(**request):
            return send(json.dumps(request))

        def seen():
            lines = Path(folder, "seen").read_text().splitlines()
            return [json.loads(line) for line in lines]

        def user(text):
            agent.ask(text)
            deadline = time.monotonic() + 10
            while agent.busy_since:
                assert time.monotonic() < deadline
                time.sleep(0.05)

        user("my private request")
        first = call(op="run", task="open a page", wait=10)
        assert first["state"] == "done" and first["reply"] == "did it", first
        (mine, _), (theirs, text) = seen()
        assert mine != theirs, "the other agent joined the user's session"
        assert "not by the user" in text and text.endswith("open a page")
        assert "show\n" in box.stdin.getvalue()
        assert "From another agent: open a page" in box.stdin.getvalue()

        call(op="run", task="and again", wait=10)
        assert seen()[-1][0] == theirs, "a follow-up lost the agent's session"
        user("yes")  # the user may answer in the box
        assert seen()[-1] == [theirs, "yes"]
        call(op="run", task="next", wait=10)
        assert seen()[-1][0] != theirs, "saw what the user said"

        slow = call(op="run", task="slow", wait=1)
        assert slow["state"] == "running" and slow["actions"] == ["Clicking"]
        assert "busy" in call(op="run", task="another")["error"]
        stopped = call(op="stop", id=slow["id"])
        assert stopped["state"] == "stopped" and not agent.busy_since, stopped
        assert "no such task" in call(op="status", id=first["id"])["error"]

        # A copy opened for an agent closes after the agent has the result.
        closed = []
        agent.close = lambda: closed.append(True)
        penguini.CLOSE_AFTER = 0.2
        threading.Thread(target=agent.watch, daemon=True).start()
        call(op="run", task="x", wait=10)
        time.sleep(1.5)
        assert not closed, "closed a copy the user opened"
        agent.close_when_done = True
        slow = call(op="run", task="slow", wait=1)
        time.sleep(1.5)
        assert not closed, "closed during a task"
        call(op="stop", id=slow["id"])
        time.sleep(1.5)
        assert closed == [True], closed
        closed.clear()
        call(op="run", task="ask for permission", wait=10)
        time.sleep(1.5)
        assert not closed, "closed while the user was being asked"
        call(op="run", task="x", wait=0)  # ends before the agent collects it
        time.sleep(2.5)
        assert not closed, "closed before the agent had the result"
        user("I am using this now")
        call(op="run", task="x", wait=10)
        time.sleep(1.5)
        assert not closed and not agent.close_when_done

        assert "empty" in call(op="run", task="  ")["error"]
        assert "unknown" in call(op="rm")["error"]
        assert "error" in send("not json")
        agent.stop("end")
    print("PASS")


if __name__ == "__main__":
    main()
