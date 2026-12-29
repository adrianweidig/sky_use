"""One direct user request on a leased Live window. No planner, OCR or implicit retries."""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys

from portable_input import BLOCKED
from risk import category
from skyuse_pilot import Halt
from . import app_inventory
from .desktop_commands import DesktopCommand, _directory, _open


class _Blocked(Exception):
    """Only fixed, public reason codes. Platform exceptions can contain private text."""


_WINDOW = re.compile(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,19}")


class _Session:
    def __init__(self, desktop, token, lease, check):
        self.desktop, self.token, self.lease, self.check = desktop, token, lease, check
        self.owner = getattr(desktop, "session", desktop)
        self.attempted = self.applied = False

    def guard(self):
        if (not isinstance(self.token, str) or not self.token or not self.lease or not callable(self.check)
                or getattr(self.desktop, "is_screen", False)
                or getattr(self.desktop, "token", None) != self.token
                or getattr(self.desktop, "session", self.desktop) is not self.owner
                or getattr(self.owner, "_input_owner", None) is not self.lease):
            raise _Blocked("input_ownership_lost")
        if getattr(self.owner, "access", None) != "control" or getattr(self.desktop, "armed", False):
            raise _Blocked("read_only_desktop")
        if self.check() is False:
            raise _Blocked("manual_stop")

    def state(self):
        self.guard()
        state = self.desktop.invoke("skyuse_status", session=self.token)
        self.guard()
        if state.get("stopped") or state.get("requires_user_resume"):
            raise _Blocked("manual_stop")
        if (state.get("error") or state.get("is_screen") or state.get("read_only")
                or state.get("access", "control") != "control" or state.get("input") is False
                or state.get("task", {}).get("goal_reached")):
            raise _Blocked("read_only_desktop")
        bounds = state.get("bounds")
        if (not _WINDOW.fullmatch(state.get("window", "")) or state.get("generation") is None
                or not isinstance(bounds, (list, tuple)) or len(bounds) != 4
                or not all(type(n) is int for n in bounds) or min(bounds[2:]) < 8):
            raise _Blocked("input_ownership_lost")
        return state

    def begin(self):
        self.initial = self.state()
        if self.initial.get("foreground") is not True:
            raise _Blocked("target_not_in_foreground")

    def before(self, *, activated=False):
        """Recheck after potentially slow registration, directory or window lookups."""
        state = self.state()
        if any(state.get(key) != self.initial.get(key) for key in ("window", "generation", "bounds")):
            raise _Blocked("input_ownership_lost")
        if not activated and state.get("foreground") is not True:
            raise _Blocked("target_not_in_foreground")
        self.attempted = True

    def result(self, reason, *, verified=False, **fields):
        return dict(applied=self.applied, verified=verified, reason=reason,
                    check_effect_before_retry=self.attempted and not verified, **fields)

    def focus(self, window, *, activated):
        self.before(activated=activated)
        response = self.desktop.invoke("skyuse_run", session=self.token, apply=True,
                                       plan=[dict(action="focus", window=window)])
        if response.get("requires_user_resume"):
            raise _Blocked("manual_stop")
        steps = response.get("steps", [])
        if (response.get("error") or response.get("stopped")
                or len(steps) != 1 or steps[0].get("action") != "focus"
                or steps[0].get("window") != window or steps[0].get("applied") is not True):
            raise _Blocked("focus_denied")
        self.applied = True

    def windows(self):
        self.guard()
        reply = self.desktop.invoke("skyuse_windows", titles=False)
        if reply.get("error"):
            raise _Blocked("window_not_found")
        return reply["windows"]

    def follow(self, window, executable, proof, kind):
        """Only attach to a foreground HWND proven to own this exact new object."""
        requested = self.result(kind + "_requested")

        def active():
            rows = [w for w in self.windows() if w.get("active") is True]
            if (len(rows) == 1 and rows[0].get("window") == window and
                    app_inventory.matches_window(window, "windows_exe", executable)):
                return rows[0]

        if not active() or not proof() or not active():
            return requested
        self.focus(window, activated=True)
        row = active()
        if not row or not proof():
            return requested
        state = self.state()
        if (state["window"] != window or state.get("foreground") is not True
                or state["bounds"] != row.get("bounds")):
            return requested
        return self.result(kind + "_verified", verified=True, window=window, bounds=list(state["bounds"]))


def _folder(session, target):
    # Never expand a username, shell variable, drive-relative path or URL.
    if not target or _directory(target) != target:
        raise _Blocked("folder_unavailable")
    path = Path.home().joinpath(target[2:]) if target == "~" or target.startswith("~/") else Path(target)
    if not app_inventory._local(path, app_inventory._remote_mounts()) or not path.is_dir():
        raise _Blocked("folder_unavailable")
    # Access is checked by the OS. Open the directory handle without reading a single entry.
    with os.scandir(path):
        if not os.access(path, os.R_OK | os.X_OK):
            raise _Blocked("folder_unavailable")
    if sys.platform == "win32":
        from .desktop_actions_explorer import prepare
        follow = prepare(session, path)
        session.before()
        os.startfile(str(path), "explore")
    else:
        # Pin Finder on macOS so opening a folder ending in .app cannot run it.
        cmd = ["/usr/bin/open", "-b", "com.apple.finder"] if sys.platform == "darwin" else ["/usr/bin/gio", "open"]
        session.before()
        subprocess.Popen([*cmd, str(path)], shell=False, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    session.applied = True
    session.guard()
    if sys.platform == "win32" and follow is not None:
        return follow()
    return session.result("folder_requested")


def _app_id(session, name):
    if len(name) > 96:
        return None
    found = session.desktop.invoke("skyuse_apps", query=name)
    matches = found.get("matches", [])
    if not matches or matches[0].get("score") != 100:
        return None
    if found.get("unique") is not True:
        raise _Blocked("ambiguous_target")
    top = matches[0]
    if (top.get("launchable") is not True or not re.fullmatch(r"[a-f0-9]{16}", top.get("id", ""))
            or category(top["name"])
            or top["name"].casefold() in BLOCKED):
        raise _Blocked("app_not_found")
    return top["id"]


def _windows(session, name, app_id):
    session.guard()
    if app_id:
        reply = session.desktop.invoke("skyuse_windows", app_id=app_id)
        if reply.get("reason") == "ambiguous":
            raise _Blocked("ambiguous_window")
        if reply.get("reason") not in (None, "not_visible") or (
                reply.get("windows") and reply.get("matched_by") != "local_app_index"):
            raise _Blocked("window_not_found")
        rows = reply["windows"]
    else:
        # Only an explicit switch may name a window by title. The query stays
        # local. A substring or an engine-truncated title never selects a target.
        reply = session.desktop.invoke("skyuse_windows", query=name, titles=True)
        rows = [w for w in reply["windows"]
                if w.get("app", "").casefold().removesuffix(".exe") == name.casefold()
                or (len(name) < 96 and w.get("title", "").casefold() == name.casefold())]
    if reply.get("error"):
        raise _Blocked("window_not_found")
    return rows


def _window(session, command):
    name = command.target
    verb = "Open app " if command.kind == "open_app" else "Switch to window "
    if _open(verb + name) != command:
        raise _Blocked("unsupported_request")
    app_id = _app_id(session, name)
    if not app_id and command.kind == "open_app":
        raise _Blocked("app_not_found")
    rows = _windows(session, name, app_id)
    if not rows and command.kind == "open_app":
        session.before()
        # Session dispatch revalidates the registration and input lease, then
        # waits for a process-bound window without ever launching a second time.
        receipt = session.desktop.invoke("skyuse_apps", id=app_id, session=session.token,
                                         apply=True, wait_window_ms=2200)
        session.applied = receipt.get("launched") is True
        session.guard()
        if receipt.get("requires_user_resume") or receipt.get("stopped"):
            raise _Blocked("manual_stop")
        if not session.applied or receipt.get("error"):
            raise _Blocked("check_effect_before_retry")
        if receipt.get("window_state") != "visible" or receipt.get("matched_by") != "local_app_index":
            return session.result("app_requested")
        rows = receipt.get("windows", [])
        # Let the splash screen settle. Never repeat a launch or chase another PID.
        if len(rows) == 1 and _WINDOW.fullmatch(rows[0].get("window", "")):
            import time
            pid = rows[0]["window"].split(".")[1]
            for i in range(10):
                time.sleep(.1)
                latest = _windows(session, name, app_id)
                if len(latest) != 1 or latest[0].get("window", "").split(".")[-1] != pid:
                    continue
                rows = latest
                if i >= 3 and rows[0].get("active") is True:
                    break
    if len(rows) != 1:
        raise _Blocked("ambiguous_window" if rows else "window_not_found")
    row = rows[0]
    window, app = row.get("window", ""), row.get("app", "")
    if not _WINDOW.fullmatch(window) or not app or app.casefold() in BLOCKED or category(app):
        raise _Blocked("window_not_found")
    if window != session.initial["window"] or session.applied:
        # A newly started app may already own the foreground. Never take it
        # back from an unrelated third window.
        activated = session.applied and (row.get("active") is True or row.get("foreground") is True)
        session.focus(window, activated=activated)
    # Check both the requested identity and the actual live stream after focus.
    current = _windows(session, name, app_id)
    state = session.state()
    if (len(current) != 1 or current[0].get("window") != window or current[0].get("app") != app
            or state.get("window") != window or state.get("foreground") is not True
            or not state.get("bounds") or state["bounds"] != current[0].get("bounds")):
        raise _Blocked("focus_denied")
    return session.result("window_focused", verified=True, window=window, bounds=list(state["bounds"]))


def execute(command, desktop, *, token, lease, full_access, check, screen=False):
    """Called only for a parsed, direct user turn. Never pass a model or screen result."""
    session = _Session(desktop, token, lease, check)
    if full_access is not True:
        return session.result("full_access_required")
    if (type(command) is not DesktopCommand
            or command.kind not in ("open_folder", "open_app", "switch_window", "draft_mail")
            or any(type(v) is not str or len(v) > 1024 or not v.isprintable()
                   for v in (command.target, command.recipient, command.subject, command.body))):
        return session.result("unsupported_request")
    try:
        session.begin()
        if command.kind == "draft_mail":
            from .desktop_actions_outlook import compose
            return compose(session, command)
        if command.recipient or command.subject or command.body:
            raise _Blocked("unsupported_request")
        if command.kind == "open_folder":
            return _folder(session, command.target)
        try:
            result = _window(session, command)
            if not screen or result["reason"] != "app_requested":
                return result
        except _Blocked as exc:
            if str(exc) != "focus_denied" or not session.applied or command.kind != "open_app" or not screen:
                raise
            result = session.result(str(exc))
        # A screen session releases the temporary controller after this turn.
        # Verify delayed foreground arrival without sending further input.
        import time
        session.guard()
        app_id = _app_id(session, command.target)
        if app_id:
            for _ in range(12):
                time.sleep(.12)
                rows = _windows(session, command.target, app_id)
                if len(rows) == 1 and rows[0].get("active") is True:
                    session.guard()
                    return session.result("window_focused", verified=True)
        return result
    except Halt:
        raise
    except _Blocked as exc:
        return session.result(str(exc))
    except Exception:
        # OS and COM exceptions may include the whole draft or a private path.
        if session.attempted:
            return session.result("check_effect_before_retry")
        return session.result({"open_folder": "folder_unavailable", "draft_mail": "outlook_unavailable",
                               "open_app": "app_not_found"}.get(command.kind, "window_not_found"))
