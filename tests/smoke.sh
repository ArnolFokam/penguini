#!/bin/sh
# Start the compositor without a screen or GPU, then stop it with SIGTERM.
set -eu

runtime=$(mktemp -d)
log="$runtime/log"
trap 'rm -rf "$runtime"' EXIT

status=0
XDG_RUNTIME_DIR="$runtime" WLR_BACKENDS=headless WLR_RENDERER=pixman \
	timeout --preserve-status -s TERM 3 "$1" >"$log" 2>&1 || status=$?

cat "$log"
[ "$status" -eq 0 ]
grep -q "output ready" "$log"
grep -q "running on WAYLAND_DISPLAY" "$log"
grep -q "stopping" "$log"
