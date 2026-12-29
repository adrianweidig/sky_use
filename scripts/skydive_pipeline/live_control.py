"""Keep a shared display read-only. Lease a real foreground window for each user turn."""
from __future__ import annotations

from contextlib import suppress
from copy import copy
import os
import re

from skyuse_pilot import Halt
from .live_scope import region
from .session_access import ControlBusy


def _inside(box, display):
    if not isinstance(box, (list, tuple)) or len(box) != 4 or any(type(n) is not int for n in box):
        return False
    x, y, w, h = box
    left, top, width, height = display
    return (w >= 8 and h >= 8 and x >= left and y >= top
            and x + w <= left + width and y + h <= top + height)


def _windows(desktop):
    result = desktop.invoke("skyuse_windows")
    if result.get("error"):
        raise Halt("window_not_found")
    return result.get("windows", ())


def access(live):
    if not (live.full_access and live.opts.apply and live.opts.activate
            and (live.screen or getattr(live, "listening_only", False) or live.opts.whole_window)):
        raise Halt("full_access_required")
    live.check()


class InputWindow:
    """A separate, exclusive input session. Never send absolute screen coordinates."""
    screen = False

    def __init__(self, live):
        from skyuse import Desktop
        self.live, self.opts, self.hud = live, copy(live.opts), getattr(live, "hud", None)
        self.desktop = Desktop()
        self.token = self.lease = None
        self.generation = None

    def acquire(self, *, switch=False):
        access(self.live)
        listener = getattr(self.live, "listening_only", False)
        if not (self.live.screen or listener) or self.token or self.desktop.token:
            raise Halt("permission_changed")
        rows = [w for w in _windows(self.desktop) if w.get("active") is True]
        if len(rows) != 1:
            raise Halt("target_not_in_foreground")
        row = rows[0]
        if not row.get("app") or not re.fullmatch(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,19}", row.get("window", "")):
            raise Halt("window_not_found")
        if listener and row["window"] != self.live.spoken_window:
            raise Halt("target_not_in_foreground")
        if not listener and switch != "app" and not _inside(row.get("bounds"), self.live.target["bounds"]):
            raise Halt("window_outside_screen")
        pid = int(row["window"].partition(".")[2])
        if pid == os.getpid() or not switch and (pid == os.getppid() or
                pid == getattr(self.opts, "studio_pid", None)):
            raise Halt("choose_input_window")
        self.target = row
        self.opts.window, self.opts.whole_window, self.opts.screen = row["window"], True, None
        self.opts.region = [0, 0, *row["bounds"][2:]]
        region(self.opts.region, row["bounds"][2:], whole=True)
        access(self.live)
        try:
            result = self.desktop.invoke("skyuse_start", window=row["window"], access="control",
                                         activate=False, goal="Respond to this explicit Live request")
        except (RuntimeError, ControlBusy):
            raise Halt("input_unavailable") from None
        if not self.desktop.token or self.desktop.token != result.get("session"):
            raise Halt("input_unavailable")
        self.token = self.desktop.token
        self.lease = getattr(getattr(self.desktop, "session", self.desktop), "_input_owner", None)
        self.live.inbox.attach(self.desktop)
        self.generation = result["stream"].get("generation")
        self.state()
        return self

    def check_native(self):
        if not self.token:
            return
        if (self.desktop.token != self.token or not self.lease
                or getattr(getattr(self.desktop, "session", self.desktop), "_input_owner", None) is not self.lease):
            raise Halt("input_ownership_lost")
        try:
            self.desktop.check()
        except RuntimeError:
            raise Halt("input_interrupted") from None

    def check(self):
        access(self.live)
        self.check_native()

    def state(self):
        self.check()
        state = self.desktop.invoke("skyuse_status", session=self.token)
        if (state.get("is_screen") or state.get("read_only") or state.get("input") is False
                or state.get("access", "control") != "control"):
            raise Halt("read_only_desktop")
        if (self.generation is None or state.get("generation") != self.generation
                or state.get("window") != self.opts.window or state.get("bounds") != self.target["bounds"]):
            raise Halt("target_changed")
        if state.get("foreground") is not True:
            raise Halt("target_not_in_foreground")
        return state

    def close(self):
        if self.token and self.desktop.token == self.token:
            with suppress(Exception):
                self.desktop.invoke("skyuse_stop", session=self.token)
        self.token = self.lease = None


def release(live):
    controller, live.controller = live.controller, None
    if controller:
        controller.close()
        if live.token and not live.inbox.reason:
            live.inbox.attach(live.desktop)


def bind(live, *, switch=False):
    access(live)
    if not live.screen and not getattr(live, "listening_only", False):
        return live
    if live.controller is not None:
        raise Halt("input_ownership_lost")
    live.controller = InputWindow(live)
    try:
        return live.controller.acquire(switch=switch)
    except BaseException:
        release(live)
        raise


def _follow(live, result):
    """Use only the exact focused process verified by the explicit user action."""
    window, bounds = result["window"], result["bounds"]
    rows = [w for w in _windows(live.desktop) if w.get("window") == window and
            w.get("active") is True and w.get("bounds") == bounds and w.get("app")]
    state = live.desktop.invoke("skyuse_status", session=live.token)
    if (len(rows) != 1 or state.get("window") != window or not state.get("foreground")
            or state.get("bounds") != bounds or not live.opts.whole_window):
        raise Halt("target_changed")
    live.check()
    live.target, live.opts.window = rows[0], window
    live.opts.region = [0, 0, *bounds[2:]]
    live.history.clear()
    live.clear_guide()
    live.after = live.advice = None
    live.bind(state)


def execute(live, command):
    from .desktop_actions import execute as perform
    # Only app launch/focus can cross displays. Typing, folders and drafts stay scoped.
    switch = "app" if command.kind in ("open_app", "switch_window") else command.kind != "type_text"
    target = bind(live, switch=switch)
    try:
        result = perform(command, target.desktop, token=target.token, lease=target.lease,
                         full_access=live.full_access, check=target.check, screen=live.screen)
        live.uncertain |= result["check_effect_before_retry"]
        if result["applied"]:
            live.actions += 1
            live.applied += 1
        if result["reason"] in ("manual_stop", "input_ownership_lost"):
            raise Halt(result["reason"])
        if result["verified"] and result.get("window") and not live.screen and not getattr(live,"listening_only",False):
            _follow(live, result)
        return result
    finally:
        release(live)
