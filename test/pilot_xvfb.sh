#!/usr/bin/env bash
# Run only in a disposable Linux container with the companion dependencies,
# Python GTK3, dbus, Xvfb, xauth and openbox. No display or network needed.
set -euo pipefail
test -f /.dockerenv
cd "$(dirname "$0")/.."
: "${SKYUSE_COMPANION_TEST_PYTHON:?Point to the test virtual environment Python}"
work=$(mktemp -d)
env -i HOME="$work" PATH="$PATH" LANG=C.UTF-8 SKYUSE_ISOLATED_XVFB=1 \
    PYTHONPATH="$PWD/scripts:$PWD/vendor/freefall/src" PYTHONDONTWRITEBYTECODE=1 \
    SKYUSE_COMPANION_TEST_PYTHON="$SKYUSE_COMPANION_TEST_PYTHON" \
dbus-run-session -- xvfb-run -a -s '-screen 0 1280x800x24 -nolisten tcp' bash -s <<'TEST'
set -euo pipefail
openbox >"$HOME/ob" 2>&1 &
wm=$!
/usr/bin/python3 -I -B test/test_x11_live.py --panel >"$HOME/fixture.log" 2>&1 &
pid=$!
trap 'kill "$pid" "$wm" 2>/dev/null || true' EXIT
for i in {1..100}; do if test -f /tmp/skyuse-ready; then break; fi; sleep .03; done
if ! test -f /tmp/skyuse-ready; then cat "$HOME/fixture.log"; exit 1; fi
"$SKYUSE_COMPANION_TEST_PYTHON" - "$pid" <<'PY'
import os,sys,asyncio,time
from pathlib import Path
import skyuse,skyuse_pilot as p
with skyuse.Desktop() as d:
 windows=d.invoke("skydive_windows")['windows']
 selected=[r for r in windows if r['window'].endswith('.'+sys.argv[1])]
 assert len(selected)==2,windows
 target=selected[0]
 opts=p.arguments(['--window',target['window'],'--region','6','6','460','202','--text','type Ada','--activate','--live'])
 result=asyncio.run(p.Portal(d,opts).run(p.config(opts),target['app']))
 print(result)
 time.sleep(.15)
 event=Path('/tmp/skyuse-events')
 records=event.read_text().splitlines() if event.exists() else []
 print('events:',records[:15])
 assert result['outcome']=='completed' and result['applied']==1 and records.count('typed-Ada')==1 and 'unexpected' not in records
PY
TEST
