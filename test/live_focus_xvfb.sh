#!/usr/bin/env bash
# Offline integration check. Use only a disposable container and its own display.
set -euo pipefail
test -f /.dockerenv
test "$(id -u)" != 0
test -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}${DBUS_SESSION_BUS_ADDRESS:-}"
test ! -d /dev/snd
test "$(ls -1 /sys/class/net)" = lo
cd "$(dirname "$0")/.."
home=$(mktemp -d)
env -i HOME="$home" PATH="$PATH" LANG=C.UTF-8 XDG_SESSION_TYPE=x11 \
    SKYUSE_ISOLATED_XVFB=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/scripts:$PWD/vendor/freefall/src" \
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
import asyncio
from pathlib import Path
import sys
from unittest.mock import patch
from freefall.audio import local_speech
from freefall.providers.fake import FakeProvider
from freefall.server import session
from skydive_pipeline.companion_live import Live, prepare
from skyuse_live import arguments
from skyuse import Desktop

with Desktop() as desktop:
    windows = desktop.invoke("skydive_windows", titles=True)["windows"]
    target, = [w for w in windows if w["window"].endswith("." + sys.argv[1])
               and w.get("title") == "SkyUse X11 Synthetic 1"]
    opts = arguments(["--window", target["window"], "--activate", "--apply", "--mic", "--stt", "whisper:small",
                      "--provider", "ollama:example", "--seconds", "20",
                      "--share-window", "--region", "7", "8", "520", "226"])
    events = []
    provider = FakeProvider(script='type "Live check"\ndone "Done"\n')
    with patch.object(local_speech, "problem", return_value=None), \
            patch("skyuse_dictate.transcribe", return_value="SkyUse, type Live check, then stop.") as hear, \
            patch.object(session, "get_provider", return_value=provider):
        config, _ = prepare(opts)
        task = Live(desktop, opts, target, events.append, config=config)
        result = asyncio.run(task.run())
    hear.assert_awaited_once()
    assert (result["reason"], result["applied"], result["verified"]) == ("voice_stop", 1, False), events
    log = Path("/tmp/skyuse-events").read_text().splitlines()
    assert log.count("typed-Live check") == 1 and "unexpected" not in log, log
    print(result)
PY
TEST
