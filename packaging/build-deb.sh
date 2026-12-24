#!/bin/sh
# Build dist/penguini_<version>_amd64.deb. Runs as root inside the build
# container (scripts/package.sh starts it); it writes to /usr/lib/penguini.
set -eu

version=$1
app=/usr/lib/penguini
stage=$(mktemp -d)
chmod 755 "$stage"

meson setup /tmp/build /src --prefix=/usr --buildtype=release
meson compile -C /tmp/build

# The environment is created where it will be installed, so its paths are right.
# It sees the system packages (GNOME bindings, Pillow) but carries its own copy
# of everything in requirements.txt.
/usr/bin/python3 -m venv --system-site-packages "$app/venv"
"$app/venv/bin/pip" install --no-cache-dir --ignore-installed \
	-r /src/packaging/requirements.txt
"$app/venv/bin/pip" uninstall -y pip setuptools

install -d "$app/agent" "$app/bin"
install -m 644 /src/agent/*.py "$app/agent/"
install -m 755 /tmp/build/penguini-prompt /tmp/build/penguini-ghost "$app/bin/"

mkdir -p "$stage/usr/lib" "$stage/DEBIAN"
cp -a "$app" "$stage/usr/lib/"
install -d "$stage/usr/bin"
printf '#!/bin/sh\nexec %s/venv/bin/python %s/agent/penguini.py "$@"\n' \
	"$app" "$app" >"$stage/usr/bin/penguini"
chmod 755 "$stage/usr/bin/penguini"
install -D -m 644 /src/packaging/penguini.desktop \
	"$stage/usr/share/applications/penguini.desktop"
install -D -m 644 /src/README.md "$stage/usr/share/doc/penguini/README.md"
if [ -f /src/LICENSE ]; then
	install -m 644 /src/LICENSE "$stage/usr/share/doc/penguini/copyright"
fi

cat >"$stage/DEBIAN/control" <<CONTROL
Package: penguini
Version: $version
Architecture: amd64
Maintainer: Penguini maintainers <noreply@github.com>
Depends: python3 (>= 3.10), python3 (<< 3.11), python3-gi, python3-pil,
 gir1.2-glib-2.0, gir1.2-gstreamer-1.0, gstreamer1.0-plugins-base,
 gstreamer1.0-plugins-good, gstreamer1.0-pipewire, libgtk-3-0, libc6 (>= 2.34),
 libglib2.0-bin, procps
Section: utils
Priority: optional
Description: Let Claude work your GNOME desktop
 Type or speak a request; Claude Code carries it out with the screen, mouse and
 keyboard. Needs GNOME on Wayland and a signed-in Claude Code.
CONTROL
# Python writes caches at run time; remove them along with the package.
printf '#!/bin/sh\nset -e\nfind %s -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true\n' \
	"$app" >"$stage/DEBIAN/prerm"
chmod 755 "$stage/DEBIAN/prerm"

mkdir -p /src/dist
dpkg-deb --root-owner-group --build "$stage" "/src/dist/penguini_${version}_amd64.deb"
chown -R "$HOST_UID:$HOST_GID" /src/dist
