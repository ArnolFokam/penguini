#!/bin/sh
# Build the installable package. Usage: scripts/package.sh [version]
set -eu
root=$(cd "$(dirname "$0")/.." && pwd)
version=${1:-$(sed -n "s/^  version: '\(.*\)',$/\1/p" "$root/meson.build")}

docker build -t penguini-build:ubuntu-22.04 \
	-f "$root/docker/ubuntu-22.04.Dockerfile" "$root/docker"
docker run --rm -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" \
	-v "$root:/src" penguini-build:ubuntu-22.04 \
	/src/packaging/build-deb.sh "$version"
