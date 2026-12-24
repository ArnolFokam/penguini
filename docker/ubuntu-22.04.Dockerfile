FROM ubuntu:22.04

RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        build-essential meson ninja-build pkg-config \
        libwlroots-dev libwayland-dev \
    && rm -rf /var/lib/apt/lists/*
