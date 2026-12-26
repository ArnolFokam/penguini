#!/bin/sh
# Drive the prompt box with synthetic input on a virtual X display.
[ -n "${IN_XVFB:-}" ] || IN_XVFB=1 exec xvfb-run -a -s "-screen 0 1280x800x24" "$0" "$@"
set -eu

out=$(mktemp)
status=$(mktemp -u)
mkfifo "$status"
exec 3<>"$status"
"$1" <&3 >"$out" &
pid=$!
trap 'kill $pid 2>/dev/null || true; rm -f "$out" "$status"' EXIT

id=$(xdotool search --sync --onlyvisible --name '^Penguini$' | head -1)
sleep 0.5

geometry() { eval "$(xdotool getwindowgeometry --shell "$id")"; }
opacity() { xprop -id "$id" _NET_WM_WINDOW_OPACITY; }
fail() { echo "FAIL: $*" >&2; exit 1; }

xdotool mousemove 0 0
xdotool windowmove --sync "$id" 100 100
geometry

[ -z "${SHOT_START:-}" ] || import -window root "$SHOT_START"

# Drag the header: the box follows and is see-through until release.
xdotool mousemove $((X + 60)) $((Y + 18)) mousedown 1
sleep 0.3
xdotool mousemove $((X + 260)) $((Y + 168))
sleep 0.3
during=$(opacity)
xdotool mouseup 1
sleep 0.3
case $during in *"= 4294967295"* | *"not found"*) fail "not transparent: $during" ;; esac
case $(opacity) in *"= 4294967295"* | *"not found"*) ;; *) fail "still transparent" ;; esac
geometry
[ "$X,$Y" = "300,250" ] || fail "moved to $X,$Y, expected 300,250"

# Drag the corner grip: the box grows.
w=$WIDTH h=$HEIGHT
xdotool mousemove $((X + w - 12)) $((Y + h - 16)) mousedown 1
sleep 0.3
xdotool mousemove $((X + w + 88)) $((Y + h + 44))
sleep 0.3
xdotool mouseup 1
sleep 0.3
geometry
[ "$WIDTH,$HEIGHT" = "$((w + 100)),$((h + 60))" ] || fail "size ${WIDTH}x$HEIGHT"

# Type, then send with the button; then send with Enter.
xdotool mousemove $((X + 80)) $((Y + 70)) click 1
xdotool type 'open spotify'
xdotool mousemove $((X + WIDTH - 55)) $((Y + HEIGHT - 20)) click 1
sleep 0.3
xdotool type 'play focus'
xdotool key Return
sleep 0.3
# While busy, typing does nothing and the button asks to stop.
geometry
before=$HEIGHT
printf '%s\n' clear busy 'you open spotify and play focus music' \
	'plan ✓ open the app\n▶ search for it' 'add I will open **Spot' \
	'add ify** first.' 'action Looking at the screen' 'action Clicking' \
	'add \n\n' 'add It is open:\n\n- playlist `Deep Focus`\n- **playing** now' \
	'note Stopped: by button' >&3
sleep 0.8
geometry
[ "$HEIGHT" -gt "$before" ] || fail "did not grow for the plan"
[ -z "${SHOT:-}" ] || import -window root "$SHOT"
geometry
xdotool type 'ignored'
xdotool key Return
xdotool mousemove $((X + WIDTH - 55)) $((Y + HEIGHT - 20)) click 1
sleep 0.3
printf 'request open spotify\nrequest play focus\nstop\n' | diff - "$out" ||
	fail "wrong output"
echo idle >&3
sleep 0.3

# The Loop box says when it is turned on and off, and leaves typing alone.
geometry
xdotool mousemove $((X + 35)) $((Y + HEIGHT - 20)) click 1
sleep 0.3
[ "$(tail -1 "$out")" = "loop on" ] || fail "loop not on"
xdotool mousemove $((X + 35)) $((Y + HEIGHT - 20)) click 1
sleep 0.3
[ "$(tail -1 "$out")" = "loop off" ] || fail "loop not off"

# Voice: Speak, Done, and the words land in the input, not yet sent.
echo voice >&3
sleep 0.3
geometry
mic_x=$((X + 35)) mic_y=$((Y + HEIGHT - 20))
xdotool mousemove $mic_x $mic_y click 1
sleep 0.3
xdotool mousemove $mic_x $mic_y click 1
sleep 0.3
[ "$(tail -2 "$out")" = "$(printf 'mic start\nmic stop')" ] || fail "mic buttons"
echo "heard open notion" >&3
sleep 0.3
[ "$(tail -1 "$out")" = "mic stop" ] || fail "sent without asking"
xdotool key Return
sleep 0.3
[ "$(tail -1 "$out")" = "request open notion" ] || fail "spoken words not sent"
xdotool type 'again'
xdotool key Return
sleep 0.3
[ "$(tail -1 "$out")" = "request again" ] || fail "not ready after idle"
# Minimize, with a window manager to do it: the box leaves the screen.
openbox >/dev/null 2>&1 &
wm=$!
sleep 1
geometry
xdotool mousemove $((X + WIDTH - 70)) $((Y + 22)) click 1
sleep 0.5
! xdotool search --onlyvisible --name '^Penguini$' >/dev/null || fail "still shown"
[ "$(tail -1 "$out")" = "hidden" ] || fail "did not say hidden"
xdotool windowactivate "$id"
sleep 0.5
xdotool search --onlyvisible --name '^Penguini$' >/dev/null || fail "not restored"
[ "$(tail -1 "$out")" = "shown" ] || fail "did not say shown"
kill $wm
echo "PASS"
