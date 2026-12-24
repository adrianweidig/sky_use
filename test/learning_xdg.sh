#!/usr/bin/env bash
# Linux-only CLI integration. Use a disposable container with --network none,
# --tmpfs /opt/skyuse-learning:rw,nosuid,nodev,exec,mode=1777,size=4m and /usr/bin/gio.
set -euo pipefail
test "$(uname -s)" = Linux
test -x /usr/bin/gio
test -w /opt/skyuse-learning
root=$(cd "$(dirname "$0")/.." && pwd)
python3 -I -B -X utf8 - "$root" <<'PY'
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

entrypoint = Path(sys.argv[1]) / "scripts/skyuse_companion.py"

with tempfile.TemporaryDirectory(dir="/opt/skyuse-learning") as temp:
    root = Path(temp)
    home = root / "home"
    home.mkdir()
    menu = home / "data/applications"
    menu.mkdir(parents=True)
    env = dict(HOME=str(home), PATH="/usr/local/bin:/usr/bin", LANG="C.UTF-8",
               XDG_DATA_HOME=str(menu.parent), XDG_DATA_DIRS=str(home / "empty"),
               XDG_STATE_HOME=str(home / "state"), XDG_CONFIG_HOME=str(home / "config"))
    entry, receipt = menu / "Panel.desktop", home / "receipt"

    def learn(*args, denied=False):
        result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", entrypoint, "learn", *args],
                                env=env, cwd=home, capture_output=True, encoding="utf-8", timeout=10)
        assert result.returncode == int(denied), (args, result.stderr, result.stdout)
        return json.loads(result.stderr if denied else result.stdout)

    def register(version):
        # Same menu path, display name and binary basename on both registrations.
        app = root / version / "panel"
        app.parent.mkdir()
        app.write_text(f'#!/bin/sh\necho {version} >> "$HOME/receipt"\n', encoding="utf-8")
        app.chmod(0o700)
        entry.write_text(f"[Desktop Entry]\nType=Application\nName=Neutral Panel\nExec={app} %U\n",
                         encoding="utf-8")

    def launch(item, expected):
        result = learn("open", item, "--apply")
        assert result["launched"] and not result["verified"]
        limit = time.monotonic() + 4
        while time.monotonic() < limit:
            if receipt.exists() and receipt.read_text().splitlines() == expected:
                return
            time.sleep(.02)
        raise AssertionError("Expected fixture did not run exactly once")

    register("first")
    assert learn("scan")["launchable"] == 1
    found = learn("find", "Neutral Panel")
    assert found["unique"] and len(found["matches"]) == 1
    item = found["matches"][0]["id"]
    assert learn("remember", item, "Pencil")["remembered"]
    assert learn("scan")["aliases"] == 1
    assert learn("find", "Pencil")["matches"][0]["id"] == item
    assert not learn("open", item)["launched"] and not receipt.exists()
    launch(item, ["first"])
    register("second")
    assert "Registration changed" in learn("open", item, "--apply", denied=True)["error"]
    scan = learn("scan")
    assert scan["added"] == scan["removed"] == 1 and scan["aliases"] == 0
    assert not learn("find", "Pencil")["matches"]
    replacement = learn("find", "Neutral Panel")["matches"][0]["id"]
    assert replacement != item
    assert "error" in learn("open", item, "--apply", denied=True)
    launch(replacement, ["first", "second"])
    entry.unlink()
    assert "Registration changed" in learn("open", replacement, "--apply", denied=True)["error"]
    assert learn("scan")["apps"] == 0
    assert receipt.read_text().splitlines() == ["first", "second"]
    print("Verified XDG scan, nickname, dry run, two explicit launches, replacement and removal.")
PY
