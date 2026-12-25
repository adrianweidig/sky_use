#!/usr/bin/env bash
# Only for disposable Linux containers. Start our own X server and synthetic
# GTK panel. No host display, real app, network, model or microphone required.
set -euo pipefail
test -f /.dockerenv
cd "$(dirname "$0")/.."
home=$(mktemp -d)
env -i HOME="$home" PATH="$PATH" LANG=C.UTF-8 XDG_SESSION_TYPE=x11 \
    SKYUSE_ISOLATED_XVFB=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/scripts" \
dbus-run-session -- xvfb-run -a -s '-screen 0 1366x768x24 -nolisten tcp' bash -s <<'TEST'
set -euo pipefail
openbox >"$HOME/openbox.log" 2>&1 &
wm=$!
/usr/bin/python3 -I -B test/test_x11_live.py --panel >"$HOME/panel.log" 2>&1 &
pid=$!
trap 'kill "$pid" "$wm" 2>/dev/null || true' EXIT
for i in {1..100}; do test -f /tmp/skyuse-ready && break; sleep .03; done
test -f /tmp/skyuse-ready || { cat "$HOME/panel.log"; exit 1; }
python3 - "$pid" <<'PY'
import json, os, select, subprocess, sys, time
from pathlib import Path
from Xlib import X, display
from Xlib.ext import shape
from skyuse import Desktop

with Desktop() as desktop:
    windows = desktop.invoke("skydive_windows", titles=True)["windows"]
    target, = [win for win in windows if win["window"].endswith("." + sys.argv[1])
               and win.get("title") == "SkyUse X11 Synthetic 1"]
connection = display.Display()
def visible():
    result = []
    for window in connection.screen().root.query_tree().children:
        attrs = window.get_attributes()
        if attrs.map_state == X.IsViewable and attrs.override_redirect:
            geo = window.get_geometry()
            if (geo.width, geo.height) in ((280, 50), (80, 80)):
                assert not window.shape_get_rectangles(shape.SK.Input).rectangles
                result.append((geo.width, geo.height))
    return sorted(result)

cmd = [sys.executable, "-I", "-B", "scripts/skyuse_live.py", "--core-only", "--window", target["window"],
       "--share-window", "--region", "7", "8", "489", "226", "--activate", "--apply", "--stdio",
       "--text", 'Show "READY"', "--seconds", "24"]
with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0) as worker:
    def send(op, **config):
        worker.stdin.write(json.dumps(dict(op=op, **config)).encode() + b"\n")
    def until(status):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and select.select([worker.stdout], [], [], 10)[0]:
            line = worker.stdout.readline()
            assert line and b"Ada" not in line and b"READY" not in line, line
            data = json.loads(line)
            print(data, flush=True)
            if data["status"] == status:
                return data
            assert "outcome" not in data, data
        raise AssertionError("Live event missing: " + status)
    try:
        assert until("found")["applied"] == 0
        time.sleep(.35)
        assert visible() == [(80, 80), (280, 50)], visible()
        send("ask", text='Type "Ada"')
        assert until("applied")["applied"] == 1
        send("ask", text='Show "READY"')
        assert until("found")["requests"] == 3
        send("stop")
        end = until("stopped")
        assert end["reason"] == "user_stop" and end["applied"] == 1 and not end["verified"]
        assert worker.wait(3) == 0
        assert not visible()
    finally:
        if worker.poll() is None:
            worker.terminate()
connection.close()
events = Path("/tmp/skyuse-events").read_text().splitlines()
assert events.count("typed-Ada") == 1 and "unexpected" not in events, events
print("One live session, two click-through layers, two OCR hints, one guarded input, clean stop.")
PY
TEST
