#!/usr/bin/env bash
# Use only the isolated test image described in docs/live-evidence.md.
set -euo pipefail
test -f /.dockerenv
test "$(id -u)" != 0
test "$(ls -1 /sys/class/net)" = lo
test -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}${DBUS_SESSION_BUS_ADDRESS:-}"
test ! -d /dev/snd
test ! -e /tmp/.X11-unix
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
work=$(mktemp -d)
mkdir -m 700 "$work/app" "$work/runtime" "$work/app/test"
cp -R "$repo/scripts" "$work/app/scripts"
cp "$repo/test/reader_x11.py" "$repo/test/directory_note_linux.py" "$work/app/test/"
export HOME="$work" CARGO_TARGET_DIR="$work/target"
cargo build --quiet --offline --locked --release --manifest-path "$repo/native/Cargo.toml"
cp "$CARGO_TARGET_DIR/release/libskyuse_vision.so" "$work/app/scripts/"
cd "$work/app"
env -i PATH="$PATH" HOME="$work" LANG=C.UTF-8 XDG_SESSION_TYPE=x11 XDG_RUNTIME_DIR="$work/runtime" \
    PYTHONDONTWRITEBYTECODE=1 GTK_A11Y=atspi NO_AT_BRIDGE=0 SKYUSE_ISOLATED_XVFB=1 \
    dbus-run-session -- xvfb-run -a -s '-screen 0 1600x900x24 -dpi 96 -nolisten tcp' bash -s <<'TEST'
set -euo pipefail
openbox --sm-disable >"$HOME/wm.log" 2>&1 &
wm=$!
trap 'kill "$wm" 2>/dev/null || true' EXIT
for i in {1..100}; do
    if xprop -root _NET_SUPPORTING_WM_CHECK | grep -q 'window id'; then break; fi
    sleep .03
done
timeout 35s python3 -I -B test/reader_x11.py
TEST
