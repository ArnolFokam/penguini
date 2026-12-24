#!/bin/sh
# Install a package on a clean Ubuntu 22.04 and check that it can start.
# Usage: scripts/test-package.sh dist/penguini_<version>_amd64.deb
set -eu
deb=$(realpath "$1")

docker run --rm -v "$deb:/tmp/penguini.deb:ro" ubuntu:22.04 sh -ec '
	export DEBIAN_FRONTEND=noninteractive
	apt-get update -qq
	apt-get install -y -qq --no-install-recommends /tmp/penguini.deb xvfb xauth >/dev/null

	test -x /usr/bin/penguini
	cd /usr/lib/penguini/agent
	/usr/lib/penguini/venv/bin/python -B -c "
import mcp.server.fastmcp, faster_whisper, PIL, penguini, voice
from mutter import Gst
Gst.init(None)
for name in (\"pipewiresrc\", \"pulsesrc\", \"videoconvert\", \"audioresample\", \"appsink\"):
    assert Gst.ElementFactory.find(name), name
assert penguini.BOX.exists() and penguini.GHOST.exists()
"
	for program in /usr/lib/penguini/bin/*; do
		status=0
		xvfb-run -a timeout 3 "$program" </dev/zero >/dev/null || status=$?
		[ "$status" -eq 124 ] || { echo "$program exited with $status"; exit 1; }
	done
	apt-get remove -y -qq penguini >/dev/null
	test ! -e /usr/lib/penguini
	echo "PACKAGE OK"
'
