#!/usr/bin/env bash
set -euo pipefail
test -e /.dockerenv
test "$EUID" -ne 0
test -z "$(printenv DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET PIPEWIRE_REMOTE PIPEWIRE_RUNTIME_DIR XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS 2>/dev/null || true)"
test "$(ls -A /sys/class/net)" = lo
test ! -e /dev/snd
test ! -e /dev/input
test ! -e /tmp/.X11-unix
test "$(stat -f -c %T /tmp)" = tmpfs
umask 077
export HOME=/tmp/user XDG_RUNTIME_DIR=/tmp/skyuse-runtime
mkdir "$HOME" "$XDG_RUNTIME_DIR"
export SKYUSE_PRIVATE_SOURCE_FIXTURE=1
exec timeout 43 dbus-run-session -- python3 -I -B /probe/orchestrate.py "$@"
