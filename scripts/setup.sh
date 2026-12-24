#!/bin/sh
# Create a local Python environment for the driver. Uses the system Python so
# that GNOME's bindings are visible; installs nothing outside this folder.
set -eu
cd "$(dirname "$0")/.."
uv venv --python /usr/bin/python3 --system-site-packages .venv
uv pip install --python .venv/bin/python -r packaging/requirements.txt
# Fetch the speech model now rather than on the first use of the microphone.
.venv/bin/python -c 'import sys; sys.path.insert(0, "agent"); import voice; voice.load_model()'
