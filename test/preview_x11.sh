#!/usr/bin/env bash
# Run only in the throwaway offline test container described in docs/codex-preview.md.
set -euo pipefail
test -f /.dockerenv
test "$(id -u)" != 0
test "$(ls -1 /sys/class/net)" = lo
test -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}${DBUS_SESSION_BUS_ADDRESS:-}"
test ! -e /tmp/.X11-unix
test ! -d /dev/snd
test "$#" = 2
test -f "$1" && test -f "$2" || exit 1
node --version
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
HOME=$(mktemp -d)
export HOME
export XDG_RUNTIME_DIR="$HOME/runtime" XDG_DATA_HOME="$HOME/.local/share"
export XDG_CONFIG_HOME="$HOME/.config" XDG_SESSION_TYPE=x11 LANG=C.UTF-8
export CARGO_NET_OFFLINE=true PIP_NO_INDEX=1 PIP_NO_INPUT=1 SKYUSE_ISOLATED_XVFB=1
mkdir -m 700 "$XDG_RUNTIME_DIR"
python3 -I -B "$1" --verify
python3 -I -B "$1" install --profile core
dbus-run-session -- xvfb-run -a -s '-screen 0 1600x900x24 -dpi 96 -nolisten tcp' \
    bash -s -- "$repo" "$2" <<'TEST'
set -euo pipefail
openbox --sm-disable >"$HOME/wm.log" 2>&1 &
wm=$!
trap 'kill "$wm" 2>/dev/null || true' EXIT
for i in {1..100}; do
    if xprop -root _NET_SUPPORTING_WM_CHECK | grep -q 'window id'; then break; fi
    sleep .03
done
timeout 75s python3 -I -B "$1/test/preview_evidence.py" --observe "$2"
TEST
