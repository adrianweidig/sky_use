#!/usr/bin/env bash
# Disposable Linux only. Scripted transcript, real local GTK/Tesseract/X11.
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
/usr/bin/python3 -I -B - >"$HOME/panel.log" 2>&1 <<'PANEL' &
from pathlib import Path
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

win = Gtk.Window(title="SkyUse speech fixture")
win.set_default_size(520, 200)
button = Gtk.Button()
label = Gtk.Label()
label.set_markup('<span font="DejaVu Sans 25">Inspect</span>')
button.add(label)
def clicked(_):
    with (Path.home() / "calls").open("a") as out:
        print("invoked", file=out)
    label.set_markup('<span font="DejaVu Sans 25">Viewed</span>')
button.connect("clicked", clicked)
win.add(button)
win.show_all()
GLib.timeout_add(450, lambda: (Path.home() / "ready").touch())
Gtk.main()
PANEL
pid=$!
trap 'kill "$pid" "$wm" 2>/dev/null || true' EXIT
for i in {1..100}; do test -f "$HOME/ready" && break; sleep .03; done
test -f "$HOME/ready" || { cat "$HOME/panel.log"; exit 1; }
python3 - "$pid" <<'PY'
import asyncio
from pathlib import Path
import sys
from unittest.mock import patch
from freefall.audio import local_speech
from skydive_pipeline.companion_live import Live, prepare
from skyuse_live import arguments
from skyuse import Desktop

with Desktop() as desktop:
    windows = desktop.invoke("skyuse_windows", titles=True)["windows"]
    target, = [w for w in windows if w["window"].endswith("." + sys.argv[1])
               and w.get("title") == "SkyUse speech fixture"]
    opts = arguments(["--window", target["window"], "--activate", "--apply", "--mic", "--stt", "whisper:small",
                      "--prepare-direct", "--seconds", "12", "--success-label", "Viewed",
                      "--share-window", "--region", "12", "16", "490", "166"])
    calls = Path.home() / "calls"
    events, plans = [], []
    invoke = desktop.invoke
    def track(name, args=None, **kwargs):
        if args is None and name == "skyuse_run":
            plans.extend(kwargs["plan"])
        return invoke(name, args, **kwargs)
    async def hear(stt, *, on_partial):
        await asyncio.sleep(.2)
        text = "SkyUse click Inspect."
        on_partial(text)
        await asyncio.sleep(.1)
        assert not plans and not calls.exists(), "Input before final recognition"
        return text
    with patch.object(local_speech, "problem", return_value=None), \
            patch("skyuse_dictate.transcribe", side_effect=hear) as stt, \
            patch.object(desktop, "invoke", side_effect=track):
        config, _ = prepare(opts)
        task = Live(desktop, opts, target, events.append, config=config)
        result = asyncio.run(task.run())
    assert result["verified"] and result["applied"] == 1, (result, events[-6:])
    stt.assert_awaited_once()
    assert len(plans) == 1 and plans[0]["via"] == "ocr" and plans[0].get("anchor")
    assert calls.read_text().splitlines() == ["invoked"]
    print(result)
PY
TEST
