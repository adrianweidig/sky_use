"""Hands-free, local wake-word mode. No image stream or input session while waiting."""
from __future__ import annotations

import asyncio
from contextlib import suppress
import os
import sys
import threading
from time import monotonic

from skyuse_pilot import Halt, Portal, local_plan
from . import live_control, live_scope, voice_guard
from .companion_live import Inbox, Live, _BoundDesktop, _TARGET_NOT_READY, _END, printable, request_options, spoken
from .desktop_commands import parse
from .live_speech import Speech


class ListenInbox(Inbox):
    """Single-use wake, stop and foreground handshake. No text commands."""
    wake_button = True
    serial = offered = pressed = 0

    def offer(self, ready):
        with self.lock:
            if not ready or self.reason:
                self.pressed = self.offered = 0
            elif not self.offered:
                self.serial += 1
                self.offered = self.serial
            return self.offered

    def take_wake(self):
        with self.lock:
            if not self.pressed or self.reason or self.pressed != self.offered:
                return False
            self.pressed = self.offered = 0
            return True

    def submit(self, op, text=None):
        if op == "wake" and type(text) is int:
            with self.lock:
                if text == self.offered and not self.reason:
                    self.pressed = text
        elif op in ("activate", "stop") and text is None:
            super().submit(op)
        else:
            self.stop("invalid_request")


class Listener:
    listening_only = True
    screen = False
    token = None
    controller = None
    voice_draft = None
    continuous_wait = True

    def __init__(self, opts, emit):
        self.opts, self.emit = opts, emit
        self.full_access = bool(opts.full_access and opts.activate and opts.apply)
        self.speech, self.inbox = Speech(self), ListenInbox()
        self.decider = None
        self.status, self.spoken_window = "listening", None
        self.requests = self.applied = self.actions = 0
        self.started = monotonic()
        self.uncertain = False

    def event(self, status, **more):
        speaking = self.speech.stage in ("listening", "quiet", "speech")
        if (self.speech.studio and getattr(self.opts, "personal_wake", False) is True):
            turn = self.inbox.offer(status == "listening" and self.speech.stage == "listening"
                                    and not self.speech.armed)
            if turn:
                more["wake_turn"] = turn
        return dict(event="listen", status=status, full_access=self.full_access,
                    mic=status=="listening" and speaking, frames=0, requests=self.requests,
                    applied=self.applied, elapsed_ms=round((monotonic()-self.started)*1000),
                    **self.speech.event(), **more)

    def announce(self, status=None, **extra):
        if status:
            self.status = status
            self.speech.queue(status, extra.get("reason"))
        elif self.full_access and self.speech.stage == "speech":
            # Remember the foreground at speech onset, before STT latency.
            self.spoken_window = voice_guard.foreground()
        self.emit(self.event(self.status, **extra))

    def check(self):
        if self.inbox.reason:
            raise Halt(self.inbox.reason)
        if self.controller:
            self.controller.check_native()

    def finish(self, reason):
        self.speech.clear()
        normal = reason in _END
        return self.event("stopped" if normal else "error", reason=reason,
                          outcome="stopped" if normal else "error", effect_unknown=self.uncertain,
                          check_effect_before_retry=bool(self.applied or self.uncertain))

    async def direct(self, task, command):
        # Parse without opening an input session. Unsupported text stays local.
        value = spoken("SkyUse " + task) if not command else task
        if not value:
            raise Halt("invalid_request")
        options = request_options(self.opts, value)
        if command:
            options.literal = command.body
        if not local_plan(options):
            raise Halt("unsupported_request")
        current = live_control.bind(self)
        try:
            options.window, options.region, options.whole_window = current.opts.window, current.opts.region, True
            portal = Portal(_BoundDesktop(current), options)
            try:
                result = await portal.run(None, current.target["app"])
            finally:
                self.applied += portal.applied
                self.actions += portal.actions
                self.uncertain |= portal.uncertain
            if result["outcome"] == "completed" and result["applied"]:
                self.announce("applied")
            elif self.uncertain:
                raise Halt("check_effect_before_retry")
            else:
                self.announce("needs_input",reason="unsupported_request")
        finally:
            live_control.release(self)

    async def accept(self, task):
        self.check()
        if not printable(task):
            self.announce("needs_input",reason="invalid_request")
            return
        self.requests += 1
        self.speech.stage = ""
        self.speech.armed = False
        self.speech.notice = ""
        if not self.full_access:
            # One explicit wake-gated draft, directly to Studio or the caller's terminal.
            self.announce("draft", draft=task)
            return
        _, task = live_scope.split_grant(task)
        if not task:
            self.announce("needs_input",reason="invalid_request")
            return
        from .live_questions import visual_question
        if visual_question(task):
            # Voice-only listening has no shared view, even with input permission.
            self.announce("needs_input", reason="vision_needs_view")
            return
        self.announce("working")
        command = parse(task)
        self.speech.app_name = ({"outlook": "Outlook", "outlook (classic)": "Outlook",
                                 "rechner": "Rechner", "chrome": "Chrome"}.get(command.target.casefold())
                                if command and command.kind in ("open_app", "switch_window") else None)
        # A previous unverified launch belongs in the session summary only.
        earlier, self.uncertain = self.uncertain, False
        try:
            if command is None or command.kind == "type_text":
                await self.direct(task,command)
            else:
                if not await Live.app_allowed(self, task, command):
                    return
                await Live.allow_focus(self)
                self.check()
                result = live_control.execute(self, command)
                if result["verified"]:
                    status = "applied"
                elif result["applied"] or result["check_effect_before_retry"]:
                    status = "unverified"
                else:
                    status = "needs_input"
                self.announce(status, reason=result["reason"])
        except Halt as e:
            if self.uncertain or str(e) not in _TARGET_NOT_READY | {
                    "unsupported_request", "provide_a_planner_for_this_task", "invalid_local_sequence", "missing_local_condition",
                    "invalid_request", "focus_denied", "keyboard_focus_unavailable"}:
                raise
            self.announce("needs_input", reason=str(e))
        finally:
            self.uncertain |= earlier

    async def run(self):
        loop, stopped = asyncio.get_running_loop(), asyncio.Event()
        self.inbox.notify = lambda: loop.call_soon_threadsafe(stopped.set)
        if self.opts.stdio:
            threading.Thread(target=self.inbox.read,args=(sys.stdin.fileno(),),
                             name="SkyUse listen stop",daemon=True).start()
        hearing = None
        stop = asyncio.create_task(stopped.wait())
        try:
            with voice_guard.stop_guard(self.inbox, self.opts.seconds):
                while True:
                    self.check()
                    self.spoken_window = None
                    self.speech.stage, self.speech.armed = "", False
                    self.announce("listening")
                    hearing = asyncio.create_task(self.speech.hear())
                    await asyncio.wait((hearing,stop),return_when=asyncio.FIRST_COMPLETED)
                    self.check()
                    task = hearing.result()
                    hearing = None
                    if task:
                        await self.accept(task)
                        task = None
                        self.spoken_window = None
                    else:
                        await asyncio.sleep(.035)
        except Halt as e:
            reason = self.inbox.reason or str(e)
        except (KeyboardInterrupt,asyncio.CancelledError):
            reason = "interrupted"
        except Exception:
            reason = self.inbox.reason or "listener_unavailable"
        finally:
            self.inbox.detach()
            for item in (hearing,stop):
                if item:
                    item.cancel()
                    with suppress(asyncio.CancelledError, Exception):
                        await item
            live_control.release(self)
            self.spoken_window = None
        return self.finish(reason)
