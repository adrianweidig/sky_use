#!/usr/bin/env bash
# The container must have its own network namespace, display and writable temp area.
set -euo pipefail

refuse() {
    printf 'Refusing to start the X11 probe (%s).\n' "$1" >&2
    exit 2
}

[[ -f /.dockerenv && "$EUID" != 0 ]] || refuse "use a non-root Docker guest"
[[ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}${XAUTHORITY:-}${DBUS_SESSION_BUS_ADDRESS:-}" ]] ||
    refuse "inherited display or session"
[[ ! -e /dev/snd && ! -e /dev/input && "$(ls -A /sys/class/net)" = lo ]] ||
    refuse "devices or network interfaces available"
[[ "$(stat -f -c %T /tmp)" = tmpfs && ! -e /tmp/.X11-unix ]] ||
    refuse "use a fresh private tmpfs at /tmp"

cd "$(dirname "$0")"
# Xlib expects a sticky socket directory, including when Xvfb runs unprivileged.
mkdir -m 1777 /tmp/.X11-unix
home=$(mktemp -d /tmp/live.XXXXXXXX)
exec env -i HOME="$home" PATH="$PATH" LANG=C.UTF-8 XDG_SESSION_TYPE=x11 \
    timeout 25s dbus-run-session -- xvfb-run -a -e /dev/stderr \
    -s '-screen 0 1366x768x24 -nolisten tcp' \
    python3 -I -B probe.py
