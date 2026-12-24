#!/bin/sh
# Build and test inside a container for one target.
# Usage: scripts/build.sh [target]   (default: ubuntu-22.04)
set -eu

root=$(cd "$(dirname "$0")/.." && pwd)
target=${1:-ubuntu-22.04}
dockerfile="$root/docker/$target.Dockerfile"

if [ ! -f "$dockerfile" ]; then
	echo "unknown target: $target. Available:" >&2
	ls "$root/docker" | sed 's/\.Dockerfile$//' >&2
	exit 1
fi

docker build -t "penguini-build:$target" -f "$dockerfile" "$root/docker"
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp \
	-v "$root:/src" -w /src "penguini-build:$target" sh -ec "
		[ -f build/$target/build.ninja ] || meson setup build/$target
		meson compile -C build/$target
		meson test -C build/$target --print-errorlogs
	"
