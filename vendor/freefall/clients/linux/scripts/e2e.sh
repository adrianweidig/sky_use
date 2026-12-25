#!/usr/bin/env bash
# Linux end-to-end test of the real backends: Xvfb, a private session bus,
# at-spi2-core and two GTK fixture windows (the target, and another app
# stacked over it). Runs on Linux only (CI: ubuntu-latest). Nothing on a
# real screen is captured or touched: each run starts its own display.
#
# Ubuntu packages:
#   sudo apt-get install -y xvfb at-spi2-core dbus dbus-x11 python3-gi gir1.2-gtk-3.0 gir1.2-gtk-4.0
#
# Set FREEFALL_PYTHON to a Python with the brain installed to also run the
# whole client against the brain with the scripted fake model.
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
# The fixture needs PyGObject, which the distribution's Python has.
FIXTURE_PYTHON=${FIXTURE_PYTHON:-/usr/bin/python3}

if [ "$(uname -s)" != "Linux" ]; then
  echo "e2e.sh runs on Linux only" >&2
  exit 2
fi

# Re-run inside a private D-Bus session so nothing reaches the user's bus.
if [ -z "${FREEFALL_E2E_INNER:-}" ]; then
  exec env FREEFALL_E2E_INNER=1 dbus-run-session -- bash "$0" "$@"
fi

SCRATCH=$(mktemp -d "${TMPDIR:-/tmp}/linux-e2e.XXXXXXXX")
PIDS=()
cleanup() {
  local result=$?
  for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null || true; done
  for p in "${PIDS[@]}"; do wait "$p" 2>/dev/null || true; done
  if [ "$result" -eq 0 ]; then
    rm -rf -- "$SCRATCH"
  else
    printf 'Xvfb test logs kept in %s\n' "$SCRATCH" >&2
  fi
}
trap cleanup EXIT

# Xvfb selects an unused display and writes the number once it is ready.
Xvfb -displayfd 3 -screen 0 1280x800x24 -nolisten tcp +extension COMPOSITE +extension RANDR \
  3>"$SCRATCH/display" >"$SCRATCH/xvfb.log" 2>&1 &
PIDS+=($!)
for _ in $(seq 100); do
  [ -s "$SCRATCH/display" ] && break
  kill -0 "${PIDS[0]}" 2>/dev/null || break
  sleep 0.05
done
if ! read -r DISPLAY_NUM <"$SCRATCH/display" || [[ ! "$DISPLAY_NUM" =~ ^[0-9]+$ ]]; then
  echo "Xvfb did not report a display" >&2
  cat "$SCRATCH/xvfb.log" >&2
  exit 1
fi
printf 'Xvfb ready on display :%s\n' "$DISPLAY_NUM"
export DISPLAY=":$DISPLAY_NUM"
export CARGO_HOME="${CARGO_HOME:-$HOME/.cargo}" RUSTUP_HOME="${RUSTUP_HOME:-$HOME/.rustup}"
export XDG_SESSION_TYPE=x11 GDK_BACKEND=x11 HOME="$SCRATCH/home"
unset WAYLAND_DISPLAY
mkdir -p "$HOME"

# The accessibility bus (at-spi2-core). The registry daemon starts on demand.
LAUNCHER=""
for c in /usr/libexec/at-spi-bus-launcher /usr/lib/at-spi2-core/at-spi-bus-launcher /usr/lib/at-spi-bus-launcher; do
  [ -x "$c" ] && LAUNCHER="$c" && break
done
if [ -z "$LAUNCHER" ]; then
  echo "at-spi-bus-launcher not found: install at-spi2-core" >&2
  exit 2
fi
"$LAUNCHER" --launch-immediately >"$SCRATCH/atspi.log" 2>&1 &
PIDS+=($!)
export NO_AT_BRIDGE=0 GTK_A11Y=atspi
sleep 0.5

start_fixture() { # script status name [arguments]
  local script=$1
  shift
  "$FIXTURE_PYTHON" "$ROOT/clients/linux/fixtures/$script" "$1" --name "$2" "${@:3}" >"$1.log" 2>&1 &
  PIDS+=($!)
  for _ in $(seq 200); do
    [ -s "$1" ] && return 0
    sleep 0.05
  done
  echo "fixture $2 did not start:" >&2
  cat "$1.log" >&2
  exit 1
}

start_fixture gtk_fixture.py "$SCRATCH/target.json" freefall-fixture --color '#2050c0' --at 100 100
start_fixture gtk_fixture.py "$SCRATCH/other.json" freefall-other --color '#e02020' --at 300 200
unset FREEFALL_GTK4_STATUS
if "$FIXTURE_PYTHON" -c 'import gi; gi.require_version("Gtk", "4.0")' 2>/dev/null; then
  GSK_RENDERER=cairo start_fixture gtk4_fixture.py "$SCRATCH/gtk4.json" freefall-gtk4
  export FREEFALL_GTK4_STATUS="$SCRATCH/gtk4.json"
elif [ "${FREEFALL_REQUIRE_GTK4:-0}" = "1" ]; then
  echo "GTK 4 check requires gir1.2-gtk-4.0" >&2
  exit 2
fi
sleep 0.5

export FREEFALL_LINUX_E2E=1
export FREEFALL_FIXTURE_STATUS="$SCRATCH/target.json"
export FREEFALL_OTHER_STATUS="$SCRATCH/other.json"
if [ "${FREEFALL_E2E_STAY:-0}" = "1" ]; then
  # Standalone case: never share state with the original client test.
  : "${FREEFALL_PYTHON:?Specify a Python interpreter with the companion and MCP extra}"
  cargo build --locked --manifest-path "$ROOT/clients/Cargo.toml" --bin freefall-linux
  "$FREEFALL_PYTHON" -B "$ROOT/clients/linux/fixtures/stay_session.py" \
    "${CARGO_TARGET_DIR:-$ROOT/clients/target}/debug/freefall-linux"
  exit
fi
cargo test --locked --manifest-path "$ROOT/clients/Cargo.toml" -p freefall-linux --test xvfb_e2e -- --nocapture --test-threads=1 "$@"
