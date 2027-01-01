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
import mcp.server.fastmcp, PIL, penguini, remote
from mutter import Gst
Gst.init(None)
for name in (\"pipewiresrc\", \"videoconvert\", \"appsink\"):
    assert Gst.ElementFactory.find(name), name
assert penguini.BOX.exists() and penguini.GHOST.exists()
"
	for program in /usr/lib/penguini/bin/*; do
		status=0
		xvfb-run -a timeout 3 "$program" </dev/zero >/dev/null || status=$?
		[ "$status" -eq 124 ] || { echo "$program exited with $status"; exit 1; }
	done
	# Other agents start "penguini mcp": it must list its tools.
	reply=$( (printf "%s\\n" \
		"{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":{\"protocolVersion\":\"2025-06-18\",\"capabilities\":{},\"clientInfo\":{\"name\":\"test\",\"version\":\"1\"}}}" \
		"{\"jsonrpc\":\"2.0\",\"method\":\"notifications/initialized\"}" \
		"{\"jsonrpc\":\"2.0\",\"id\":2,\"method\":\"tools/list\"}"; sleep 3) | timeout 20 penguini mcp 2>/dev/null)
	for tool in run_task task_status stop_task; do
		case $reply in *$tool*) ;; *) echo "penguini mcp lacks $tool"; exit 1 ;; esac
	done
	apt-get remove -y -qq penguini >/dev/null
	test ! -e /usr/lib/penguini
	echo "PACKAGE OK"
'
