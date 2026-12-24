#!/usr/bin/env bash
# Opt-in Linux smoke test. Use a disposable test home and the companion's Python.
# SKYUSE_NATIVE_TEST_HOME=/tmp/skyuse SKYUSE_NATIVE_TEST_PYTHON=/tmp/brain/bin/python bash test/native_xvfb.sh
# Needs the locked Cargo crates cached, GTK3 with PyGObject, AT-SPI, dbus, Xvfb, xauth and xdotool.
set -euo pipefail
test "$(uname -s)" = Linux
root=$(cd "$(dirname "$0")/.." && pwd)
: "${SKYUSE_NATIVE_TEST_PYTHON:?Set the path to the installed companion Python}"
: "${SKYUSE_NATIVE_TEST_HOME:?Set a disposable SkyUse build directory}"
test -x "$SKYUSE_NATIVE_TEST_PYTHON"
test -e "$root/vendor/freefall/clients/linux/fixtures/gtk_fixture.py"

# Do not inherit any display, bus, user configuration, credentials or provider settings.
session=$(mktemp -d)
trap 'rm -rf -- "$session"' EXIT
env -i HOME="$session" PATH="$PATH" LANG=C.UTF-8 CARGO_NET_OFFLINE=true \
    CARGO_HOME="${CARGO_HOME:-$HOME/.cargo}" RUSTUP_HOME="${RUSTUP_HOME:-$HOME/.rustup}" \
    dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24 -nolisten tcp' \
    bash -s -- "$root" "$SKYUSE_NATIVE_TEST_PYTHON" "$SKYUSE_NATIVE_TEST_HOME" <<'TEST'
set -euo pipefail
root=$1
brain=$2
build=$3
export NO_AT_BRIDGE=0 GTK_A11Y=atspi GDK_BACKEND=x11
pids=()
cleanup() {
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    for pid in "${pids[@]}"; do wait "$pid" 2>/dev/null || true; done
}
trap cleanup EXIT
for launcher in /usr/libexec/at-spi-bus-launcher /usr/lib/at-spi2-core/at-spi-bus-launcher /usr/lib/at-spi-bus-launcher; do
    if test -x "$launcher"; then break; fi
done
test -x "$launcher"
"$launcher" --launch-immediately &
pids+=("$!")
fixture() {
    /usr/bin/python3 -B "$root/vendor/freefall/clients/linux/fixtures/gtk_fixture.py" \
        "$HOME/$1.json" --name "$2" --color "$3" --at "$4" "$5" &
    pids+=("$!")
    for _ in {1..100}; do test -s "$HOME/$1.json" && return 0; sleep 0.05; done
    return 1
}
fixture target freefall-fixture '#2050c0' 100 100
fixture other freefall-other '#e02020' 300 200
before=$(xdotool getmouselocation --shell)
export FREEFALL_FAKE_SCRIPT_FILE="$HOME/plan.txt"
printf 'type #1 "Ada"\npress #3\ndone "fixture finished"\n' > "$FREEFALL_FAKE_SCRIPT_FILE"
"$brain" -I -B -X utf8 - "$root" "$build" <<'PY'
import json
from pathlib import Path
import sys
import time

root, home = map(Path, sys.argv[1:])
sys.path.insert(0, str(root / "scripts"))
from skyuse_native_client import run

args = ["--offline", "--provider", "fake:fixture", "--decider", "fake", "--private", "freefall-fixture",
        "--mode", "background", "--yes", "--text", "Fill the Name field with Ada and use Press me"]
code = run(args, home=home, python=Path(sys.executable), source=root / "vendor" / "freefall")
if code:
    raise SystemExit(code)
for _ in range(50):
    target = json.loads((Path.home() / "target.json").read_text())
    other = json.loads((Path.home() / "other.json").read_text())
    if other["name"] or other["pressed"]:
        raise SystemExit("Unexpected input in the overlapping window.")
    if target["name"] == "Ada" and target["pressed"] == 1:
        break
    time.sleep(0.05)
else:
    raise SystemExit("The fixture did not receive exactly one press and the expected text.")
PY
test "$before" = "$(xdotool getmouselocation --shell)"
echo 'Verified private text and press, untouched overlapping app and stationary pointer.'
TEST
