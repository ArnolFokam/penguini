FROM ubuntu:22.04

# The second line of packages is only for the UI tests.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        build-essential meson ninja-build pkg-config libgtk-3-dev \
        xvfb xauth xdotool x11-utils \
    && rm -rf /var/lib/apt/lists/*
