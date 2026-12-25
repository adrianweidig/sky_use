#!/usr/bin/env bash
# Only run in a disposable, offline Linux container. Never reuse a host bus or display.
set -euo pipefail
test -f /.dockerenv
test "$(id -u)" != 0
test -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}${DBUS_SESSION_BUS_ADDRESS:-}"
if test -d /tmp/.X11-unix; then
    test -z "$(find /tmp/.X11-unix -mindepth 1 -maxdepth 1 -print -quit)"
fi
test ! -d /dev/snd
test "$(ls -1 /sys/class/net)" = lo
here=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "$here/../.." && pwd)
out=${SKYUSE_EVIDENCE_OUT:-/evidence}
test -d "$out" && test -w "$out"
for name in skyuse-live.mp4 skyuse-live.png events.json; do
    if test -e "$out/$name" || test -L "$out/$name"; then
        echo "Output already exists. Choose an empty output directory." >&2
        exit 1
    fi
done

# Reproduce the core-only layout without writing an installation to the host.
work=$(mktemp -d)
mkdir -m 700 "$work/app" "$work/runtime"
cp -R "$repo/scripts" "$work/app/scripts"
guard=vendor/freefall/src/freefall/safety/acting.py
(cd "$repo" && cp --parents "$guard" "$work/app/")
ln -s "$(python3 -c 'import sys; print(sys.prefix)')" "$work/app/pipeline-venv"
cd "$work/app"
env -i PATH="$PATH" HOME="$work" LANG=C.UTF-8 XDG_SESSION_TYPE=x11 XDG_RUNTIME_DIR="$work/runtime" \
    PYTHONDONTWRITEBYTECODE=1 GTK_A11Y=atspi NO_AT_BRIDGE=0 PYTHONPATH="$work/app/scripts" \
    SKYUSE_ISOLATED_XVFB=1 SKYUSE_EVIDENCE_OUT="$out" SKYUSE_NOTE_LOG="$work/notelog" \
    SKYUSE_FIXTURE_DIR="$here" \
    dbus-run-session -- xvfb-run -a -s '-screen 0 1920x1080x24 -dpi 104 -nolisten tcp' bash -s <<'TEST'
set -euo pipefail
openbox --config-file "$SKYUSE_FIXTURE_DIR/openbox.xml" >"$HOME/wm.log" 2>&1 &
wm=$!
/usr/libexec/at-spi-bus-launcher --launch-immediately >"$HOME/atspi.log" 2>&1 &
ax=$!
sleep .27
python3 "$SKYUSE_FIXTURE_DIR/note.py" &
app=$!
trap 'kill "$app" "$wm" "$ax" 2>/dev/null || true' EXIT
for i in {1..100}; do test -s "$SKYUSE_NOTE_LOG" && break; sleep .03; done
test -s "$SKYUSE_NOTE_LOG" || { cat "$HOME/wm.log" "$HOME/atspi.log"; exit 1; }
timeout 65s python3 "$SKYUSE_FIXTURE_DIR/film.py" "$app"
TEST
