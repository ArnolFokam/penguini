#!/bin/sh
# The ghost cursor goes where told, stays off the point itself, and exits.
[ -n "${IN_XVFB:-}" ] || IN_XVFB=1 exec xvfb-run -a -s "-screen 0 1280x800x24" "$0" "$@"
set -eu

pipe=$(mktemp -u)
mkfifo "$pipe"
exec 3<>"$pipe"
"$1" <&3 &
pid=$!
trap 'kill $pid 2>/dev/null || true; rm -f "$pipe"' EXIT
fail() { echo "FAIL: $*" >&2; exit 1; }

# It appears without being told anything, and stays.
id=$(xdotool search --sync --onlyvisible --name '^Penguini ghost$' | head -1)
sleep 6
xdotool search --onlyvisible --name '^Penguini ghost$' >/dev/null || fail "hidden"
echo "400 300" >&3
echo "600 500" >&3
sleep 1
eval "$(xdotool getwindowgeometry --shell "$id")"
[ "$X,$Y" = "602,502" ] || fail "at $X,$Y, expected 602,502"

xdotool mousemove 600 500
eval "$(xdotool getmouselocation --shell)"
[ "$WINDOW" != "$id" ] || fail "the ghost covers the point"
# Hidden, it stays away even when moved; shown, it is where it was sent.
echo hide >&3
echo "200 100" >&3
sleep 1
! xdotool search --onlyvisible --name '^Penguini ghost$' >/dev/null || fail "not hidden"
echo show >&3
sleep 1
eval "$(xdotool getwindowgeometry --shell "$id")"
[ "$X,$Y" = "202,102" ] || fail "shown at $X,$Y, expected 202,102"
echo "PASS"
