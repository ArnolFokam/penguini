# Penguini

Type a request in a floating box; Claude Code carries it out on your GNOME
desktop using the screen, mouse and keyboard.

## Install (Ubuntu 22.04, x86-64)

    wget https://github.com/ArnolFokam/penguini/releases/latest/download/penguini_amd64.deb
    sudo apt install ./penguini_amd64.deb

Then start **Penguini** from the applications menu, or run `penguini`. You also
need [Claude Code](https://claude.com/claude-code), signed in. The speech model
is downloaded the first time the app starts. To remove it:
`sudo apt remove penguini`.

## Run from a checkout

    scripts/setup.sh    # once: local Python environment (needs uv)
    scripts/build.sh    # once: builds the box in a container
    ./penguini

Needs GNOME on Wayland (tried on 22.04) and a signed-in Claude Code.
Screenshots of your monitors are sent to Claude.

**Stop:** Super+Shift+Escape from anywhere, or the box's Stop button. Closing
the box also stops it. A request also stops after 80 actions or 10 minutes (in
loop mode each turn has these limits).

**Minimize:** **–** hides Penguini from every screen, phantom cursor included.
Click its icon in the dock to bring it back. The agent keeps working while it is
hidden, and Super+Shift+Escape still stops it. When a request ends, check it: the
agent may be waiting for your answer.

**Loop mode:** tick **Loop** before sending. The agent sets an objective with
success criteria, then repeats: plan and act, then evaluate and reflect, until
the criteria are met. It pauses when it needs your answer. It gives up after 10
rounds or an hour. Unticking Loop lets the current turn finish and ends there.

**It acts on your real, logged-in desktop.** It is told to ask before sending,
deleting, buying or entering passwords. That is an instruction to the model, not
a lock: text on screen could mislead it. Watch it while it works.

An orange phantom cursor stays on screen while Penguini runs, and glides to each
spot before the agent clicks, drags or scrolls there. It is only a marker: your
real pointer still moves too. The arrow itself swallows clicks, so it sits just
off the point; you cannot click through the arrow.

**Clipboard:** long text is pasted rather than typed, and the agent can copy
text in an app and read it exactly. After pasting,
what was on your clipboard is put back. Copying in an app replaces it, and what
the agent reads is sent to Claude, so don't leave passwords there. It uses
GNOME's own clipboard interface, with `xclip` as a fallback if it is installed.

**Voice:** click Speak, talk, click Done. The words appear in the input; check
them, then press Send. Speech is transcribed on this machine by faster-whisper
(`PENGUINI_WHISPER` picks the model, default `small`; `PENGUINI_LANGUAGE`, e.g.
`en`, skips language detection). Recording stops by itself after a minute.

While it works, the box shows the agent's plan as a checklist, with what it says
and does streaming underneath.

All requests go to one Claude Code session for as long as the app runs.
Set `PENGUINI_MODEL` to choose a model.

## Releases

`main` only changes through pull requests, and a pull request can merge only once
its build passes. GitHub Actions builds, tests and install-tests the package on
every pull request and again after the merge. Push a
tag to publish a release:

    git tag v0.2.0 && git push origin v0.2.0

## Layout

| Path | Role |
|---|---|
| `penguini` | starts the app |
| `agent/penguini.py` | box to Claude Code, stop shortcut, limits |
| `agent/driver.py` | the tools the model gets (an MCP server) |
| `agent/mutter.py` | screen capture and input through GNOME |
| `agent/voice.py` | microphone and speech to text |
| `ui/prompt.c` | the floating box |
| `ui/ghost.c` | the phantom cursor |
| `docker/`, `scripts/` | setup and container build |

## Build and test

    scripts/build.sh                 # default target: ubuntu-22.04

This needs Docker, installs nothing on the host, and runs the UI tests on a
virtual display. Binaries are written to `build/<target>/`. To add a target,
create `docker/<target>.Dockerfile`; the app currently looks for the
`ubuntu-22.04` build.

`tests/live/` holds checks that use your real desktop. They move the pointer, so
keep your hands off while they run:

- `desktop.py`: the pointer lands where asked and typing arrives.
- `clickthrough.py`: clicks arrive with the phantom cursor showing.
- `fake_box.py`: the whole chain with a real Claude Code session (run it as its
  docstring says).
