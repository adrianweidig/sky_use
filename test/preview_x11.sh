#!/usr/bin/env bash
# Run only in the throwaway offline test container described in docs/codex-preview.md.
set -euo pipefail
test -z "${OPENAI_API_KEY:-}${CODEX_HOME:-}"
test -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}${DBUS_SESSION_BUS_ADDRESS:-}${XAUTHORITY:-}"
test -f /.dockerenv
test "$(id -u)" != 0
test "$(ls -1 /sys/class/net)" = lo
test ! -e /tmp/.X11-unix
test ! -d /dev/snd
if [[ "$#" == 3 && ( "$3" == "--codex-review" || "$3" == "--receipts" ) ]]; then
    test -x /release/codex
else
    test "$#" = 2
fi
test -f "$1" && test -f "$2" || exit 1
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
export TMPDIR=/tmp
HOME=$(mktemp -d /tmp/skyuse-preview.XXXXXXXXXX)
export HOME
export XDG_RUNTIME_DIR="$HOME/runtime" XDG_DATA_HOME="$HOME/.local/share"
export XDG_CACHE_HOME="$HOME/.cache" XDG_STATE_HOME="$HOME/.local/state"
export XDG_CONFIG_HOME="$HOME/.config" XDG_SESSION_TYPE=x11 LANG=C.UTF-8
export CARGO_NET_OFFLINE=true PIP_NO_INDEX=1 PIP_NO_INPUT=1 SKYUSE_ISOLATED_XVFB=1
mkdir -m 700 "$XDG_RUNTIME_DIR"
node --version
python3 -I -B "$1" --verify
python3 -I -B "$1" install --profile core
dbus-run-session -- xvfb-run -a -s '-screen 0 1600x900x24 -dpi 96 -nolisten tcp' \
    bash -s -- "$repo" "$2" "${3:-}" <<'TEST'
set -euo pipefail
openbox --sm-disable >"$HOME/wm.log" 2>&1 &
wm=$!
trap 'kill "$wm" 2>/dev/null || true' EXIT
for i in {1..100}; do
    if xprop -root _NET_SUPPORTING_WM_CHECK | grep -q 'window id'; then break; fi
    sleep .03
done
if [[ "$3" == "--codex-review" ]]; then
    timeout --kill-after=5s 90s python3 -I -B "$1/test/preview_review.py" "$2"
elif [[ "$3" == "--receipts" ]]; then
    timeout --kill-after=5s 180s python3 -I -B "$1/test/preview_receipts.py" "$2"
else
    timeout --kill-after=5s 75s python3 -I -B "$1/test/preview_evidence.py" --observe "$2"
fi
TEST
