# Penguini

A bare wlroots compositor, the starting point for Penguini. It paints its
output a solid colour. It has no windows and no input handling yet.

## Build and test

Needs Docker. Nothing is installed on the host.

    scripts/build.sh                 # default target: ubuntu-22.04

The binary is written to `build/<target>/penguini`.

## Targets

| Target         | wlroots |
|----------------|---------|
| `ubuntu-22.04` | 0.15    |

To add one, create `docker/<target>.Dockerfile` with the build dependencies.
A distribution with a different wlroots release will also need source changes,
because the wlroots API is not stable between releases.

## Running on the host

The host needs the wlroots runtime library (`libwlroots10` on Ubuntu 22.04).
Inside a Wayland desktop it opens as a window. Press Ctrl+C to stop it.
