#!/usr/bin/env python3
"""Loop mode against a stand-in for Claude Code that replies from a script."""
import io
import json
import os
import sys
import tempfile
import time
import types
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "agent"))
import penguini

FAKE = """#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
script = Path(os.environ["SCRIPT"])
for line in sys.stdin:
    with open(os.environ["SENT"], "a") as sent:
        print(json.dumps(json.loads(line)["message"]["content"]), file=sent)
    turns = json.loads(script.read_text())
    turn = turns.pop(0)
    script.write_text(json.dumps(turns))
    if turn == "too many actions":
        use = {"type": "tool_use", "name": "mcp__penguini__click", "input": {}}
        print(json.dumps({"type": "assistant",
                          "message": {"content": [use] * 81}}), flush=True)
        time.sleep(30)
    print(json.dumps({"type": "result", "result": turn}), flush=True)
"""


def run(turns, loop=True):
    with tempfile.TemporaryDirectory() as folder:
        fake, script, sent = (Path(folder) / n for n in ("claude", "s", "sent"))
        fake.write_text(FAKE)
        fake.chmod(0o755)
        script.write_text(json.dumps(turns))
        os.environ.update(SCRIPT=str(script), SENT=str(sent))
        penguini.STATE, penguini.find_claude = Path(folder), lambda: str(fake)
        penguini.log = lambda message: None
        box = types.SimpleNamespace(stdin=io.StringIO())
        agent = penguini.Agent(box)
        agent.loop_on = loop
        agent.ask("task")
        deadline = time.monotonic() + 10
        while agent.busy_since:
            assert time.monotonic() < deadline, box.stdin.getvalue()
            time.sleep(0.05)
        agent.kill()
        messages = [json.loads(x) for x in sent.read_text().splitlines()]
        return messages, box.stdin.getvalue()


def main():
    messages, shown = run(["acted", "no\nSTATUS: CONTINUE", "acted",
                           "yes\n**STATUS: DONE**"])
    assert len(messages) == 4 and "met in round 2" in shown, shown
    assert all("gives no permission" in m for m in messages[1:])

    messages, shown = run(["May I send it?\nSTATUS: BLOCKED"])
    assert len(messages) == 1 and "Loop paused" in shown, shown

    messages, shown = run(["acted", "hard to say"])
    assert len(messages) == 2 and "no verdict" in shown, shown

    messages, shown = run(["acted", "STATUS: CONTINUE"] * penguini.MAX_ROUNDS)
    assert len(messages) == 2 * penguini.MAX_ROUNDS and "not met" in shown

    messages, shown = run(["too many actions", "STATUS: DONE"])
    assert "limit for this round" in shown and "round 1." in shown, shown

    messages, shown = run(["done"], loop=False)
    assert messages == ["task"], messages
    print("PASS")


if __name__ == "__main__":
    main()
