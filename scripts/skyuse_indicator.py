"""Optional Windows ready badge. No autostart, screen acquisition or input."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

POLL = .35


def _path():
    root = Path(os.environ.get("LOCALAPPDATA", ""))
    if not root.is_absolute():
        raise OSError("No local profile")
    return root / "SkyUse" / "indicator.json"


def _read():
    try:
        with _path().open("rb") as stream:
            payload = stream.read(257)
        if len(payload) > 256:
            return False, "invalid"
        value = json.loads(payload)
    except FileNotFoundError:
        return False, "unset"
    except (ValueError, RecursionError):
        return False, "invalid"
    if (type(value) is not dict or set(value) != {"standby", "revision"}
            or type(value["standby"]) is not bool or not isinstance(value["revision"], str)
            or len(value["revision"]) != 16 or any(c not in "0123456789abcdef" for c in value["revision"])):
        return False, "invalid"
    return value["standby"], value["revision"]


def _save(enabled):
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    revision = secrets.token_hex(8)
    temp = path.with_name(f".indicator-{revision}.tmp")
    output = temp.open("x", encoding="ascii")
    try:
        with output:
            json.dump({"standby": enabled, "revision": revision}, output)
        # A Windows reader can briefly hold the old file without delete
        # sharing. Keep it intact if the error is a persistent permission issue.
        for delay in (.015, .04, .08, 0):
            try:
                temp.replace(path)
                break
            except PermissionError:
                if not delay:
                    raise
                time.sleep(delay)
    finally:
        temp.unlink(missing_ok=True)


def _observe(done, on_idle=None):
    # Never load the renderer for a host with no explicit opt-in.
    active = False
    next_idle = 0.0
    try:
        while not done.is_set():
            try:
                enabled, _ = _read()
            except OSError:
                enabled = False
            if enabled or active:
                from indicator import standby
                standby(enabled)
                active = enabled
            if on_idle is not None and time.monotonic() >= next_idle:
                next_idle = time.monotonic() + 5.0
                on_idle()
            done.wait(POLL)
    except (ImportError, OSError, RuntimeError):
        return  # the optional renderer must never disrupt the MCP transport
    finally:
        if active:
            standby(False)


def watch(on_idle=None):
    """Start once per long-lived host. Call the returned stop function in finally."""
    if sys.platform != "win32":
        return lambda: None
    done = threading.Event()
    threading.Thread(target=_observe, args=(done, on_idle), name="SkyUse badge preference", daemon=True).start()
    return done.set


def _worker(revision):
    from indicator import reserve_standby_helper, closeSlot

    # Keep one explicitly requested helper through client disconnects. Its
    # lifetime must not depend on which MCP process currently draws the badge.
    slot = reserve_standby_helper()
    if not slot:
        return 0
    try:
        return _display(revision)
    finally:
        closeSlot(slot)


def _display(revision):
    from indicator import _Standby

    # The display slot is still exclusive. Take over promptly if its current
    # owner goes away, without examining other clients or capturing a window.
    worker = _Standby(retry=.15)
    try:
        while not worker.closed.is_set():
            enabled, current = _read()
            if not enabled and current != revision:
                break  # a later "off" dismisses even a temporary badge
            if worker.ident is None:
                worker.start()
            worker.closed.wait(POLL)
    finally:
        worker.closed.set()
        if worker.ident is not None:
            worker.join(1)
    return 0


def _show(revision, owner):
    child = subprocess.Popen(
        [sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--worker", revision],
        creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    until = time.monotonic() + 3
    while not owner():
        if child.poll() is not None:
            if owner():
                return  # a competing owner acquired the badge
            raise OSError("Badge owner not confirmed")
        if time.monotonic() >= until:
            child.terminate()  # only this invocation's unconfirmed child
            child.wait(timeout=2)
            raise OSError("Badge startup timed out")
        time.sleep(.04)


def cli(args):
    if list(args) in (["--help"], ["-h"]):
        print("skyuse indicator on|off|status|show\n"
              "on/off saves a per-user standby preference. show starts a temporary badge until off or sign-out.")
        return 0
    if len(args) != 1 or args[0] not in ("on", "off", "show", "status"):
        print("Usage: skyuse indicator on|off|status|show", file=sys.stderr)
        return 2
    if sys.platform != "win32":
        print("The ready badge requires Windows.", file=sys.stderr)
        return 2
    try:
        from indicator import standby_owner, standby_helper

        enabled, revision = _read()
        command = args[0]
        if command in ("on", "off"):
            desired = command == "on"
            if enabled != desired or revision in ("invalid", "unset") or (not desired and (standby_owner() or standby_helper())):
                _save(desired)
            if not desired:
                # Let a subsequent "show" distinguish the old, exiting owner.
                deadline = time.monotonic() + 1
                while (standby_owner() or standby_helper()) and time.monotonic() < deadline:
                    time.sleep(.025)
        elif command == "show" and not standby_helper() and (enabled or not standby_owner()):
            _show(revision, lambda: standby_helper() and standby_owner())
        state = {"enabled": _read()[0], "owner": standby_owner()}
        if command == "status":
            state["standalone"] = standby_helper()
        print(json.dumps(state))
        return 0
    except (ImportError, OSError, RuntimeError, subprocess.TimeoutExpired):
        print("Cannot confirm the Windows ready badge. Check the user profile and SkyUse installation.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        raise SystemExit(_worker(sys.argv[2]))
    raise SystemExit(cli(sys.argv[1:]))
