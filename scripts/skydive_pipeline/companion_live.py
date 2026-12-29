"""Local interactive control of one SkyUse window. No web server or persistent queue."""
from __future__ import annotations

import asyncio
from contextlib import suppress
import json
import os
import re
import sys
import threading
from time import monotonic
from types import SimpleNamespace

from skyuse_pilot import Halt, Portal, config as pilot_config
from .live_questions import GUIDE as _GUIDE, SHOW as _SHOW, is_question, lookup, visual_question
from .local_commands import _QUOTED, _TYPING
from .session_end import End, classify
from . import live_scope, live_control, live_scroll
from .live_speech import Speech
from .live_voice import STOP as _VOICE_STOP


_STOP = re.compile(r"(?:(?:sky ?use)[ ,:]+)?" + _VOICE_STOP.pattern, _VOICE_STOP.flags)
_VOICE = re.compile(r"sky ?use[ ,:]+(.+)", re.I)
_SPOKEN_ACTION = re.compile(rf"({_SHOW}|click|klicke?(?: auf)?|press|drücke|haz clic en|clique sur|clique em|"
                            rf"clicca(?: su)?|fai clic su|premi|点击|按下)(?: +|(?<=[一-鿿]))(.+)", re.I)
_TYPE_WORDS = "|".join(sorted(_TYPING | {"gõ"}))
_SPOKEN_TYPE = re.compile(rf"(?:{_TYPE_WORDS})(?: +|(?<=[一-鿿]))(.+)", re.I)
_AFTER_TYPE = re.compile(r"(?:, *| +)(?:then stop|dann stopp|poi (?:fermati|ferma|interrompi)|rồi dừng|sau đó dừng)[.!。]?$", re.I)
_TYPE_CONTEXT = re.compile(r"\s(?:into|in (?:the|this|das|den)|vào|then|dann|rồi|sau đó|poi|"
                           r"nel(?:la)? (?:campo|finestra)|e (?:clicca|premi|invia|apri))\s", re.I)
_ADVICE = ("WAIT", "DONE", "REPLAN", "ACT", "SAFETY_BLOCK")
_END = ("interrupted", "manual_stop", "time_limit", "user_stop", "input_closed", "voice_stop")
_TARGET_NOT_READY = {"target_not_in_foreground", "window_not_found", "window_outside_screen",
                     "choose_input_window", "input_unavailable"}


def printable(value, limit=1024):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable() and bool(value.strip())


def spoken(text, *, planner=False):
    """Local transcription is not a request without the wake phrase. Stop is always accepted."""
    if not printable(text):
        return None
    if _STOP.fullmatch(text.strip()):
        raise Halt("voice_stop")
    heard = _VOICE.fullmatch(text.strip())
    if not heard:
        return None
    task = heard[1].strip()
    if planner:
        # A local text/vision planner needs the entire instruction, including
        # conditions and the requested destination. Do not quote it as a label.
        return task if printable(task) else None
    simple = _SPOKEN_ACTION.fullmatch(task)
    label = lookup(task)
    # A label itself may start with a verb, e.g. 输入框在哪里 ("where is
    # the input field?"). Only an explicit Show can gain quotes below.
    if label is not None and (not label or not simple or not re.fullmatch(_SHOW, simple[1], re.I)):
        return task
    typing = _SPOKEN_TYPE.fullmatch(task)
    if typing:
        body = typing[1].removesuffix(".").removesuffix("。")
        # Only a single literal can become direct input. Never append an
        # inferred click, Enter, application switch or destination to it.
        if re.fullmatch(_QUOTED, body):
            task = "Type " + body
        elif any(ch in body for ch in '"„“”«»「」') or _TYPE_CONTEXT.search(body):
            raise Halt("provide_a_planner_for_this_task")
        else:
            task = f'Type "{body}"'
        return task if printable(task) else None
    if simple and not any(ch in simple[2] for ch in '"„“”«»「」'):
        body = label or simple[2].removesuffix(".").removesuffix("。")
        task = f'{simple[1]} "{body}"'
    return task if printable(task) else None


def instruction(data, *, wake_button=False):
    """Only the voice-only channel supports a single-use wake button."""
    def unique(entries):
        if len(dict(entries)) != len(entries):
            raise ValueError("duplicate")
        return dict(entries)
    try:
        if len(data) > 8192:
            raise ValueError("oversized")
        obj = json.loads(data.decode("utf-8"), object_pairs_hook=unique)
        if type(obj) is dict:
            if (wake_button and obj.get("op") == "wake" and set(obj) == {"op", "turn"}
                    and type(obj["turn"]) is int and 0 < obj["turn"] < 2**31):
                return "wake", obj["turn"]
            if obj.get("op") == "ask" and set(obj) == {"op", "text"} and printable(obj["text"]):
                return "ask", obj["text"]
            if set(obj) == {"op"} and obj.get("op") in ("stop", "status", "activate"):
                return obj["op"], None
    except (ValueError, RecursionError):
        pass
    return "invalid", None


class Inbox:
    """Never replay a queued task. Stop interrupts even a synchronous native wait."""

    def __init__(self, initial=None):
        self.lock = threading.Lock()
        self.pending = ("text", initial) if initial else None
        self.active = bool(initial)
        self.notice = None
        # A dropped request may be hidden by a later status notice. Keep
        # track of conflicts even before the accepted request starts.
        self.conflicts = self.at_claim = 0
        self.reason = None
        self.interrupt = None
        self.activation = None
        self.notify = None

    def stop(self, reason):
        with self.lock:
            if self.reason:
                return
            self.reason = reason
            self.pending = None
            if self.interrupt:
                self.interrupt()
            if self.notify:
                self.notify()

    def attach(self, desktop):
        # Only the current session's stop handle. Never open a named event by
        # name or stop a different worker after a lease has expired.
        with self.lock:
            token = desktop.token
            # The Windows readers' stop event belongs to the whole group.
            # A local stop wakes our own loop and closes our own token only.
            if sys.platform == "win32" and getattr(getattr(desktop, "session", None), "access", None) == "observe":
                return
            if sys.platform == "win32" and getattr(getattr(desktop, "session", None), "event", None):
                from sky import K
                owner = desktop.session
                self.interrupt = lambda: (desktop.token == token and desktop.session is owner
                                          and owner.event and K.SetEvent(owner.event))
            elif getattr(desktop, "dll", None) is not None:
                self.interrupt = lambda: (desktop.token == token and desktop.dll is not None
                                          and desktop.dll.close("Manuelle Übernahme oder Stopp."))

    def detach(self):
        with self.lock:
            self.interrupt = self.notify = None
            self.pending = None

    def submit(self, op, text=None):
        if op == "stop":
            self.stop("user_stop")
            return
        with self.lock:
            if self.reason:
                return
            if op == "activate" and self.activation is False:
                self.activation = True
            elif op == "ask" and not self.active:
                self.pending = ("stdio", text)
                self.at_claim = self.conflicts
                self.active = True
                if self.notify:
                    self.notify()
            else:
                if op != "status":
                    self.conflicts += 1
                self.notice = "busy" if op == "ask" else "status" if op == "status" else "invalid"

    def take(self):
        with self.lock:
            value = self.pending, self.notice
            self.pending = self.notice = None
            return value

    def claim_voice(self):
        with self.lock:
            if self.active or self.reason:
                self.conflicts += 1
                return False
            self.at_claim = self.conflicts
            self.active = True
            return True

    def done(self):
        with self.lock:
            self.active = False

    def read(self, fd):
        # os.read avoids holding sys.stdin's buffer lock at interpreter exit.
        line = b""
        try:
            while not self.reason:
                chunk = os.read(fd, 4096)
                if not chunk:
                    break
                parts = (line + chunk).split(b"\n")
                line = parts.pop()
                for data in parts:
                    self.submit(*instruction(data, wake_button=getattr(self, 'wake_button', False)))
                if len(line) > 8192:
                    return self.stop("invalid_request")
        except OSError:
            pass
        self.stop("input_closed")


def request_options(opts, text):
    return SimpleNamespace(window=opts.window, region=opts.region, provider=opts.provider, decider=opts.decider,
                           text=text, live=opts.apply, success_label=opts.success_label, allow_hosted=False,
                           activate=False, core_only=opts.core_only, fps=opts.fps, studio_live=True,
                           whole_window=bool(getattr(opts, "whole_window", False) or getattr(opts, "screen", None)),
                           studio_local_url=getattr(opts, "studio_local_url", None))


def _check_decision(decider):
    if decider is not None:
        try:
            decider.check_binding()
        except ValueError:
            raise Halt("local_decision_changed") from None


def _local_config(request):
    config = pilot_config(request)
    if config is None:
        return None  # a direct command, no optional dependency
    from freefall.safety.egress import screen_stays_local
    # This session consents to one local planner and an optional local
    # decider. A Freefall profile may also name backups for other clients.
    config.fallback = []
    config.allowed_providers = []
    config.allowed_deciders = []
    config.live_provider = config.grounder = config.pointer = ""
    config.stt = "off"  # the isolated dictation path owns the microphone
    if (config.provider != (request.provider or "fake:demo") or config.decider != request.decider
            or not screen_stays_local(config)):
        raise Halt("external_model_requires_allow_hosted")
    return config


def prepare(opts):
    """Check optional dependencies before opening a microphone, overlay or window."""
    config = watch = None
    if getattr(opts, "prepare_direct", False) and (
        not opts.mic or opts.provider or opts.watch or opts.ground or opts.decider != "local"
    ):
        raise Halt("invalid_local_preparation")
    if (opts.mic or opts.provider) and opts.core_only:
        raise Halt("companion_required")
    if getattr(opts, "image_provider", None):
        from .provider_service import cloud_config
        if not opts.share_image_questions or opts.apply or opts.activate or opts.provider or opts.watch:
            raise Halt("permission_changed")
        try:
            cloud_config(opts.image_provider)
        except (ValueError, OSError):
            raise Halt("provider_unavailable") from None
    if opts.mic:
        from freefall.audio import local_speech
        if not local_speech.is_local(opts.stt) or local_speech.problem(opts.stt):
            raise Halt("dictation_model")
    # Only a question skips the planner preflight. The explicit, quoted
    # Show command can open an ordinary session for later model requests.
    if opts.provider and (not is_question(opts.text or "") or visual_question(opts.text)):
        config = _local_config(request_options(opts, opts.text or "Live"))
    if opts.watch:
        from .config import Settings
        from .connection import require_input
        from .task import Task
        try:
            settings = Settings.load()
            endpoint = require_input(settings, "image")
            if getattr(endpoint, "remote", False):
                raise Halt("local_vision_required")
            # Pin this validated settings object through the entire session.
            watch = Task(opts.watch, settings, opts.success_label)
        except (ValueError, OSError, RuntimeError):
            raise Halt("local_vision_required") from None
    return config, watch


def advice_stream(desktop, state, task, opts):
    from .inference import live_schedule
    from .watcher import DecisionStream
    if getattr(desktop, "is_screen", False):
        dll, foreground = desktop.dll, desktop.foreground
    elif sys.platform == "win32":
        from engine import dll, U
        foreground = U.GetForegroundWindow
    else:
        dll, foreground = desktop.dll, desktop.io.foreground
    return DecisionStream(dll, task, state, opts.watch, opts.region, foreground, **live_schedule(task.settings))


def locate(reply, region, text):
    """A cropped result list, fuzzy match or ambiguous line must not produce a target pin."""
    rows = reply.get("targets", [])
    if reply.get("source") != "ocr" or reply.get("error"):
        raise Halt("ocr_unavailable")
    if (reply.get("truncated") or not isinstance(rows, (list, tuple))
            or type(reply.get("count")) is not int or len(rows) != reply["count"]
            or any(not isinstance(row, dict) or not isinstance(row.get("label"), str) for row in rows)):
        return "ambiguous", None
    norm = lambda s: " ".join(s.casefold().split())
    exact = [r for r in rows if norm(r["label"]) == norm(text)]
    if len(exact) != 1:
        return ("ambiguous" if exact else "searching"), None
    box = exact[0].get("box") or []
    conf = exact[0].get("confidence", 100)
    if (not isinstance(box, (list, tuple)) or len(box) != 4 or any(type(i) is not int for i in box)
            or type(conf) not in (int, float) or not 50 <= conf <= 100):
        return "searching", None
    l, t, w, h = box
    x, y, width, height = region
    if not (x <= l and y <= t and 0 < w <= x + width - l and 0 < h <= y + height - t):
        return "searching", None
    # This point is a hint only. Leave room for the visible ring below the
    # label, or beside it when the label sits on the bottom edge.
    if t + h + 10 < y + height:
        return "found", (l + w // 2, t + h + 10)
    if l + w + 10 < x + width:
        return "found", (l + w + 10, t + h // 2)
    return "found", (l + w // 2, t + h - 1)


class _BoundDesktop:
    """Borrow the running desktop from the companion for one Pilot turn."""

    def __init__(self, live, draft=None, follow=None):
        self.live = live
        self.draft = draft
        self.follow = follow
        self.token = live.token
        self.session = getattr(live.desktop, "session", live.desktop)
        self.input_desktop = live.desktop

    def check(self):
        self.live.check()

    def invoke(self, name, **args):
        live = self.live
        state = live.state()
        if not state.get("foreground"):
            raise Halt("target_not_in_foreground")
        if name == "skyuse_start":
            if args["window"] != live.opts.window or args.get("activate"):
                raise Halt("target_changed")
            return dict(session=self.token, stream=state)
        if args.get("session") != self.token:
            raise Halt("input_ownership_lost")
        if name == "skyuse_run":
            if getattr(live, "screen", False):
                raise Halt("read_only_desktop")
            if args["apply"] is not live.opts.apply:
                raise Halt("permission_changed")
            for step in args["plan"]:
                if ("window" in step or step["action"] == "focus"
                        or step.get("region", live.opts.region) != live.opts.region):
                    raise Halt("target_changed")
            if args["apply"] and sys.platform == "darwin":
                # AppKit's hit testing also sees non-interactive panels.
                live.hud.hide()
            if self.draft:
                args["plan"] = self.draft.restrict(live, args["plan"])
            if self.follow and not self.follow.permits(live, state, args["plan"]):
                raise Halt("no_scroll_context")
        elif name not in ("skyuse_observe", "skyuse_inspect") or args.get("region") != live.opts.region:
            raise Halt("target_changed")
        if name == "skyuse_observe" and args.get("preview") and getattr(live.opts, "whole_window", False):
            with live_scope.permit_preview(state):
                result = live.desktop.invoke(name, **args)
        else:
            result = live.desktop.invoke(name, **args)
        if name == "skyuse_run" and not args["apply"]:
            for item in result.get("steps", []):
                if live.in_region(item.get("point")):
                    live.point = tuple(item["point"])
                    break
        return result


class Live:
    """Keep capture and any requested input lease across sequential requests."""

    # One open device while waiting for the wake phrase, even across long
    # stretches of silence. The post-cue deadline and Stop still take priority.
    continuous_wait = True

    def __init__(self, desktop, opts, target, emit, *, config=None, watch=None):
        self.desktop, self.opts, self.target, self.emit = desktop, opts, target, emit
        self.config, self.watch = config, watch
        self.screen = getattr(desktop, "is_screen", False)
        # A new question-only window needs no input reservation. Questions in
        # an already authorized control session leave its scope unchanged.
        self.image_provider = getattr(opts, "image_provider", None)
        self.reader = (not self.screen and not opts.apply and not opts.activate
                       and (bool(self.image_provider) or is_question(opts.text or "")))
        self.full_access = bool(getattr(opts, "full_access", False) and opts.apply and opts.activate)
        self.speech = Speech(self)
        self.controller = None
        self.inbox = Inbox(opts.text or opts.ground)
        self.waiting_view = None
        self.grounder = self.decider = None
        self.started = monotonic()
        self.token = self.lease = self.generation = None
        self.hud = self.watcher = self.job = self.portal = self.mic = None
        self.origin, self.status = "session", "ready"
        self.label = self.advice = self.point = self.after = None
        self.shape = self.caption = None
        self.history = []
        self.expires = 0.
        self.verified = self.uncertain = False
        self.stop_after_typing = self.typing_requested = False
        self.frames = self.applied = self.actions = self.requests = 0
        self.last_event = self.next_scan = 0.
        self.changed_until = self.last_status = 0.
        self.scanned_frame = 0
        self.last_sample = None
        self.sample_revision = 0
        self.voice_draft = None
        self.scroll = self.scroll_candidate = None
        self.dirty = True

    def event(self, status, **extra):
        return dict(event="live", status=status, origin=self.origin, frames=self.frames,
                    mode="drive" if self.opts.apply else "guide", requests=self.requests,
                    applied=self.applied, actions=self.actions, verified=self.verified,
                    mic=self.mic is not None and self.speech.stage in ("listening", "quiet", "speech"),
                    full_access=self.full_access, elapsed_ms=round((monotonic() - self.started) * 1000),
                    **self.speech.event(),
                    **({"advice": self.advice} if self.advice else {}), **extra)

    def announce(self, status=None, **extra):
        if status:
            self.status = status
            self.last_status = monotonic()
            self.speech.queue(status, extra.get("reason"))
        self.emit(self.event(self.status, **extra))
        self.last_event = monotonic()

    def finish(self, reason):
        ok = self.verified and reason == "goal_verified"
        outcome = "completed" if ok else "stopped" if reason in _END else "error"
        status = "verified" if ok else "stopped" if outcome == "stopped" else "error"
        return self.event(status, outcome=outcome, reason=reason, effect_unknown=self.uncertain,
                          check_effect_before_retry=bool(self.applied or self.uncertain))

    def check(self):
        if self.inbox.reason:
            raise Halt(self.inbox.reason)
        owner = getattr(self.desktop, "session", self.desktop)
        if not self.token or self.token != self.desktop.token or (not self.screen and not self.reader and not self.lease):
            raise Halt("input_ownership_lost")
        # On Esc the portable watchdog can close the feed and release its
        # lock between two ticks. Keep the reason from our own stopped feed.
        try:
            self.desktop.check()
        except RuntimeError as err:
            end = getattr(owner, "end_reason", None) or classify(str(err))
            if str(err) == "Tastaturziel nicht prüfbar. Eingabe angehalten.":
                raise Halt("keyboard_focus_unavailable") from None
            raise Halt({End.MANUAL: "manual_stop", End.FOCUS: "input_interrupted",
                        End.INDICATOR: "indicator_closed", End.IDLE: "time_limit",
                        End.DESKTOP: "desktop_unavailable"}.get(end, "capture_ended")) from None
        if self.reader and (self.lease is not None or getattr(owner, "access", None) != "observe"):
            raise Halt("permission_changed")
        if not self.screen and getattr(owner, "_input_owner", None) is not self.lease:
            raise Halt("input_ownership_lost")
        if self.controller:
            self.controller.check_native()

    def validate(self, state, *, bind=False):
        if bind or not live_scroll.active(state):
            self.scroll = self.scroll_candidate = None
        elif self.scroll and not self.scroll.current(self):
            self.scroll = None
        if self.screen:
            if not (state.get("is_screen") and state.get("read_only") and state.get("input") is False):
                raise Halt("permission_changed")
        elif self.reader:
            if (state.get("access") != "observe" or state.get("read_only") is not True
                    or state.get("input") is not False):
                raise Halt("permission_changed")
        elif state.get("read_only") or (self.opts.apply and state.get("input") is False):
            raise Halt("read_only_desktop")
        if (state.get("window") != self.opts.window or state.get("bounds") != self.target["bounds"]
                or state.get("generation") is None or not bind and state["generation"] != self.generation):
            raise Halt("target_changed")
        if bind:
            self.generation = state["generation"]
        return state

    def state(self):
        self.check()
        return self.validate(self.desktop.invoke("skyuse_status", session=self.token))

    def in_region(self, point):
        x, y, w, h = self.opts.region
        return (isinstance(point, (list, tuple)) and len(point) == 2 and all(type(n) is int for n in point)
                and x <= point[0] < x + w and y <= point[1] < y + h)

    def bind(self, state):
        if self.generation != state.get("generation"):
            # A user-requested refocus may reattach capture. Frame numbers
            # from an earlier generation cannot be compared to this one.
            self.after = None
        self.validate(state, bind=True)
        w, h = state["bounds"][2:]
        live_scope.region(self.opts.region, (w, h), whole=self.screen or getattr(self.opts, "whole_window", False))
        _, _, rw, rh = self.opts.region
        self.stream = self.desktop.frames(self.opts.region, size=(min(144, rw), min(90, rh)))
        self.dirty, self.last_sample, self.point = True, None, None
        if self.watch:
            self.watcher = advice_stream(self.desktop, state, self.watch, self.opts)

    async def allow_focus(self):
        if not (sys.platform == "win32" and self.opts.stdio and self.opts.activate and self.opts.report_owner):
            return
        self.inbox.activation = False
        self.emit(self.event("activating", owner=os.getpid()))
        end = monotonic() + 5
        while not self.inbox.activation:
            if self.inbox.reason or monotonic() > end:
                raise Halt(self.inbox.reason or "focus_denied")
            await asyncio.sleep(.01)
        self.inbox.activation = None

    async def refocus(self):
        # A foreground change never causes an automatic focus fight. Only a
        # *new*, typed request may use the original --activate permission.
        await self.allow_focus()
        self.state()
        if self.watcher:
            self.watcher.stop()
            self.watcher = self.advice = None
        result = self.desktop.invoke("skyuse_run", session=self.token, apply=True,
                                     plan=[dict(action="focus", window=self.opts.window)])
        if result.get("requires_user_resume"):
            raise Halt("manual_stop")
        if result.get("error") or result.get("stopped"):
            raise Halt("focus_denied")
        state = self.desktop.invoke("skyuse_status", session=self.token)
        if not state.get("foreground"):
            raise Halt("focus_denied")
        self.bind(state)

    def sample(self):
        value = self.stream.next()
        if value is not None:
            self.frames += 1
            if self.last_sample != value:
                self.sample_revision += 1
                if self.last_sample:
                    self.changed_until = monotonic() + .6
                self.dirty = True
                if self.grounder:
                    self.grounder.dirty = True
                if self.point and (self.label or self.grounder):
                    self.status = "tracking"
                self.clear_guide()
                self.last_sample = bytes(value)

    def clear_guide(self):
        self.point = self.shape = self.caption = None
        self.expires = 0.

    def paint(self):
        if self.expires and monotonic() >= self.expires:
            self.clear_guide()
        state = self.state()
        if not state.get("foreground"):
            self.hud.hide()
            return False
        hint = self.status
        if self.status in ("ready", "listening", "idle"):
            hint = self.advice or ("changed" if monotonic() < self.changed_until else self.status)
        if (not self.speech.armed and self.speech.stage in ("quiet", "listening", "speech", "transcribing")
                and self.status in ("ready", "listening", "idle")):
            hint = "listening"
        elif self.speech.stage in ("speaking", "speech", "warming", "transcribing", "opening"):
            hint = self.speech.stage
        elif self.speech.armed:
            hint = "awake"
        self.hud.update(state["bounds"], hint, self.event(hint)["mic"], self.point, self.shape, self.caption)
        return True

    def assess(self):
        if not self.watcher:
            return
        report = self.watcher.report()
        if report["state"] == "unavailable":
            raise Halt("local_vision_unavailable")
        latest = report.get("latest") or {}
        previous = self.advice
        self.advice = None
        if (report["state"] == "live" and latest.get("generation") == self.generation
                and 0 <= latest.get("age_ms", 9999) <= 1500 and latest.get("state") in _ADVICE):
            self.advice = latest["state"]
        if previous != self.advice:
            self.announce()

    def scan(self):
        if not (self.opts.success_label or self.label) or monotonic() < self.next_scan:
            return
        if not self.dirty and (self.scanned_frame == self.frames or monotonic() < self.next_scan + 1):
            return
        self.scanned_frame = self.frames
        self.next_scan = monotonic() + .22
        self.dirty = False
        if self.opts.success_label:
            verifier = Portal(_BoundDesktop(self), request_options(self.opts, "verify"))
            verifier.begin(dict(session=self.token, stream=self.state()))
            if verifier.check_label(self.after):
                self.verified, self.uncertain = True, False
                return
        if self.label:
            self.check()
            reply = self.desktop.invoke("skyuse_inspect", session=self.token, ocr=True,
                                        region=self.opts.region, match=self.label)
            self.validate(reply["stream"])
            if not self.state().get("foreground"):
                return
            # If a changed crop arrived during OCR, skip its stale pin.
            self.sample()
            if self.dirty:
                return
            status, self.point = locate(reply, self.opts.region, self.label)
            if status != self.status:
                self.announce(status)

    async def listen(self):
        try:
            task = await self.speech.hear()
            if not task:
                if self.speech.notice in ("command_expired", "wake_missing", "echo_ignored"):
                    self.scroll = None
                await asyncio.sleep(.035)
                return None
            from .desktop_commands import parse
            grant, _ = live_scope.split_grant(task)
            if grant or parse(task) is not None:
                return task, False
            raw = "SkyUse " + task
            heard = _VOICE.fullmatch(raw.strip()) if printable(raw) else None
            typing = _SPOKEN_TYPE.fullmatch(heard[1]) if heard else None
            ending = _AFTER_TYPE.search(typing[1]) if typing else None
            if ending and not self.opts.provider:
                # The closing instruction is outside the literal. Keep it
                # in the planner's full request when one is configured.
                raw = raw.strip()[:heard.start(1) + typing.start(1) + ending.start()]
            try:
                return spoken(raw, planner=bool(self.opts.provider)), bool(ending)
            except Halt as exc:
                # This one refusal is a parse result before any input. A user
                # can rephrase it. Device loss and explicit stops stay terminal.
                if str(exc) != "provide_a_planner_for_this_task":
                    raise
                self.announce("needs_input", reason=str(exc))
                return None
        finally:
            self.speech.armed = False
            self.speech.stage = ""

    async def silence(self):
        self.voice_draft = None
        if self.mic:
            pending, self.mic = self.mic, None
            pending.cancel()
            with suppress(asyncio.CancelledError):
                await pending
        self.speech.clear(end=False)

    def _decision(self):
        if self.decider is None:
            try:
                from skyuse_decision_bridge import SkyUseDecider
                self.decider = SkyUseDecider()
            except Exception:
                raise Halt("local_decision_required") from None
        else:
            _check_decision(self.decider)
        return self.decider

    async def app_allowed(self, task, command):
        """Give a selected decision model a veto, never access to an app, screen or typed text."""
        if (command.kind not in ("open_app", "switch_window")
                or getattr(self.opts, "decider", "local") != "skyuse"):
            return True
        from .desktop_commands import app_intent
        self.check()
        try:
            decider = Live._decision(self)
            allowed = await decider.confirms_app(app_intent(task, command), command.kind)
        except Exception:
            self.check()
            self.announce("needs_input", reason="app_check_unavailable")
            return False
        self.check()
        if allowed is not True:
            self.announce("needs_input", reason="app_check_unclear")
            return False
        return True

    async def accept(self, origin, text, draft=None):
        await self.silence()
        previous, self.scroll, self.scroll_candidate = self.scroll, None, None
        self.requests += 1
        self.origin = origin
        if visual_question(text):
            self.clear_guide()
            self.label = None
            self.announce("working")
            self.job = asyncio.create_task(self._answer_image(text))
            return
        label = lookup(text)
        if (self.reader or self.image_provider or self.screen and not self.opts.apply and is_question(self.opts.text or "")) and label is None:
            self.clear_guide()
            self.label = None
            self.inbox.done()
            self.announce("needs_input", reason="question_only")
            return
        self.typing_requested = label is None and origin == "mic" and bool(_SPOKEN_TYPE.fullmatch(text))
        self.label = None
        self.clear_guide()
        self.dirty, self.next_scan = True, 0
        follow = live_scroll.request(text) if label is None else None
        if follow is not None:
            # Never pass an ambiguous continuation to a planner or borrow
            # full access. A continuation consumes its one chance up front.
            if (not follow or origin not in ("stdio", "mic") or not self.inbox.active
                    or draft or not previous or not previous.current(self)):
                self.inbox.done()
                self.announce("needs_input", reason="no_scroll_context")
                return
            text = previous.command()
        if draft and (origin != "mic" or not draft.current(self, text)):
            self.inbox.done()
            self.announce("needs_input", reason="prepared_target_changed")
            return
        if self.grounder:
            if origin == "text":
                self.announce("tracking")
                self.inbox.done()
                return
            self.grounder.close()
            self.grounder = None
        # A question consumes the whole turn, including a possible leading
        # grant or an invalid tail. Neither is an instruction to act.
        if label is not None:
            if not label:
                self.announce("needs_input", reason="invalid_label")
            else:
                self.label = label
                if draft:
                    self.point = draft.point
                    if not self.opts.success_label:
                        self.dirty = False
                        self.scanned_frame = self.frames
                        self.next_scan = monotonic() + .22
                    self.announce("found", prepared=True)
                else:
                    self.announce("tracking")
            self.inbox.done()
            return
        from .desktop_commands import parse
        grant, text = live_scope.split_grant(text)
        command = parse(text)
        self.speech.app_name = ({"outlook": "Outlook", "outlook (classic)": "Outlook",
                                 "rechner": "Rechner", "chrome": "Chrome"}.get(command.target.casefold())
                                if command and command.kind in ("open_app", "switch_window") else None)
        if grant and not self.full_access:
            self.inbox.done()
            self.announce("needs_input", reason="full_access_required")
            return
        if not text:
            self.inbox.done()
            self.announce("ready")
            return
        if command and command.kind != "type_text":
            try:
                if not self.full_access:
                    self.announce("needs_input", reason="full_access_required")
                    return
                self.announce("working")
                if not await self.app_allowed(text, command):
                    return
                if self.screen:
                    await self.allow_focus()
                try:
                    receipt = live_control.execute(self, command)
                except Halt as e:
                    if str(e) not in _TARGET_NOT_READY:
                        raise
                    self.announce("needs_input", reason=str(e))
                    return
                if receipt["verified"]:
                    status = "applied"
                elif receipt["applied"] or receipt["check_effect_before_retry"]:
                    status = "unverified"
                else:
                    status = "needs_input"
                self.announce(status, reason=receipt["reason"])
            finally:
                self.inbox.done()
            return
        if self.screen and not self.full_access and (not self.opts.provider or command):
            self.inbox.done()
            self.announce("needs_input", reason="screen_guide_only")
            return
        target = self
        if self.screen and self.full_access:
            try:
                target = live_control.bind(self)
            except Halt as e:
                if str(e) not in _TARGET_NOT_READY:
                    raise
                self.inbox.done()
                self.announce("needs_input", reason=str(e))
                return
        opts = request_options(target.opts, text)
        if command:
            # An explicitly dictated literal is never passed to a planner or parsed again.
            self.typing_requested = True
            opts.literal, opts.provider, opts.studio_local_url = command.body, "", None
        try:
            config = None if command or follow else self.config or _local_config(opts)
            # A literal or a direct local plan has no Freefall session.
            decision = self._decision() if config is not None and opts.decider == "skyuse" else None
        except Halt as e:
            live_control.release(self)
            self.inbox.done()
            if str(e) in ("local_decision_required", "local_decision_changed"):
                if opts.provider:
                    raise
                # Only this explicit direct turn was rejected. No portal exists
                # yet and no input was attempted. Never retry with another model.
                self.announce("needs_input", reason="app_check_unavailable")
                return
            self.announce("needs_input", reason=str(e))
            return
        if opts.provider and not opts.live:
            from .companion_guide import Guide
            self.portal = Guide(_BoundDesktop(self), opts)
        else:
            self.portal = Portal(_BoundDesktop(target, draft, previous if follow else None), opts)
            if (not follow and not grant and not command and not draft and config is None
                    and origin in ("text", "stdio", "mic") and self.inbox.active):
                self.scroll_candidate = live_scroll.Scroll.candidate(self, text)
        self.portal.live_decider = decision
        self.announce("working")
        self.job = asyncio.create_task(self.portal.run(config, target.target["app"]))

    async def _answer_image(self, question):
        from . import local_vision
        from .protected_planner import Checked, require
        target = getattr(self.config, "_skyuse_checked", None)
        external = self.image_provider
        if external:
            if (not getattr(self.opts, "share_image_questions", False) or self.opts.apply
                    or self.opts.activate or self.full_access or not (self.reader or self.screen)):
                raise Halt("permission_changed")
        elif not isinstance(target, Checked):
            return None
        try:
            if not external:
                require(target)
            reply = _BoundDesktop(self).invoke("skyuse_observe", session=self.token, preview=True,
                                                region=self.opts.region, timeout_ms=300)
            self.validate(reply["stream"])
            jpeg = local_vision.crop(reply, self.opts.region)
            if external:
                if not self.state().get("foreground"):
                    raise Halt("target_not_in_foreground")
                text = await local_vision.answer(None, jpeg, question, self.opts.lang, external=external)
            else:
                text = await local_vision.answer(target, jpeg, question, self.opts.lang)
            if not self.state().get("foreground"):
                raise Halt("target_not_in_foreground")
            return text
        except Halt:
            raise
        except Exception:
            self.check()
            return None

    def collect(self):
        if self.portal:
            self.applied += self.portal.applied
            self.actions += self.portal.actions
            self.uncertain |= self.portal.uncertain
            if self.portal.after_input is not None:
                self.after = self.portal.after_input
            self.portal = None

    def settle(self):
        job, self.job = self.job, None
        if self.portal is None:
            # Image replies are separate from action receipts and never reach a Portal.
            try:
                answer = job.result()
            finally:
                self.inbox.done()
            if answer is None:
                self.announce("needs_input", reason="provider_unavailable" if self.image_provider else "vision_unavailable")
            else:
                self.announce("guided", visual_answer=answer)
                self.speech.queue_answer(answer)
            return
        decision = self.portal.live_decider
        try:
            result = job.result()
            if self.scroll_candidate and self.scroll_candidate.confirmed(self, self.portal, result):
                self.scroll = self.scroll_candidate
        except Halt as e:
            if str(e) in ("prepared_target_changed", "no_scroll_context") and not self.portal.applied:
                # Both guards reject before invoking the input backend.
                self.portal.uncertain = False
                self.announce("needs_input", reason=str(e))
                return
            if str(e) != "provide_a_planner_for_this_task":
                raise
            self.announce("needs_input", reason=str(e))
            return
        except Exception:
            # A binding can retire between preflight and Freefall's brain creation.
            _check_decision(decision)
            raise
        finally:
            self.scroll_candidate = None
            self.collect()
            live_control.release(self)
            self.inbox.done()
        if decision is not None:
            # A mid-turn rejection can also arrive as a stopped task receipt.
            self.uncertain |= result["effect_unknown"]
            _check_decision(decision)
        if result["verified"]:
            self.verified, self.uncertain = True, False
        elif self.typing_requested and self.opts.apply and result["outcome"] == "completed" and not result["applied"]:
            self.announce("needs_input", reason="action_unconfirmed_check_effect")
        elif result["outcome"] == "completed":
            self.announce("applied" if result["applied"] else "guided")
        elif result["outcome"] == "unverified":
            self.announce("unverified")
        elif result["outcome"] == "needs_input" and not result["effect_unknown"]:
            self.announce("needs_input")
        else:
            self.uncertain |= result["effect_unknown"]
            raise Halt("check_effect_before_retry" if self.uncertain else "request_stopped")

    async def tick(self):
        state = self.state()
        pending, notice = self.inbox.take()
        if notice == "status":
            self.announce()
        elif notice:
            self.emit(self.event("busy" if notice == "busy" else "needs_input",
                                 reason="busy" if notice == "busy" else "invalid_request"))
        # Typing in Studio takes focus. Keep only a new read-only image question
        # while the user switches back. Never bring a window forward, take a
        # background preview, or replay an action. state() checks the same window,
        # generation, size and session on every tick, including after a switch.
        if self.waiting_view:
            question, deadline = self.waiting_view
            if monotonic() >= deadline or self.inbox.conflicts != self.inbox.at_claim:
                self.waiting_view = None
                self.inbox.done()
                self.announce("needs_input", reason="vision_wait_expired")
                return
            if state.get("foreground"):
                self.waiting_view = None
                pending = question
            else:
                return
        if not state.get("foreground"):
            await self.silence()
            self.hud.hide()
            self.clear_guide()
            self.advice = self.last_sample = None
            if self.grounder:
                self.grounder.close()
                self.grounder = None
            if self.job:
                raise Halt("target_not_in_foreground")
            if (pending and pending[0] in ("text", "stdio") and visual_question(pending[1])
                    and (self.image_provider or getattr(self.config, "_skyuse_checked", None))):
                self.origin = pending[0]
                self.waiting_view = (pending, monotonic() + 15)
                self.announce("paused", reason="vision_waiting_view")
                return
            if (not pending or pending[0] != "stdio" or not self.opts.activate
                    or is_question(pending[1]) or live_scroll.request(pending[1]) is not None):
                if pending:
                    self.origin = pending[0]
                    self.inbox.done()
                if self.status != "paused" or pending:
                    self.announce("paused", reason="target_not_in_foreground")
                return
            await self.refocus()
        if self.status == "paused":
            self.announce("idle")
        self.sample()
        self.assess()
        if self.job and self.job.done():
            self.settle()
        if self.verified:
            return
        if self.stop_after_typing and not self.job:
            raise Halt("voice_stop")
        if self.mic and self.mic.done():
            finished, self.mic = self.mic, None
            text, stop_after = finished.result() or (None, False)
            if text and self.inbox.claim_voice():
                self.stop_after_typing = stop_after
                pending = "mic", text, self.voice_draft
            self.voice_draft = None
        if pending:
            await self.accept(*pending)
        if not self.job:
            if self.stop_after_typing:
                raise Halt("voice_stop")
            self.scan()
            if (self.speech.queued and self.mic and not self.speech.armed
                    and self.speech.stage in ("quiet", "listening")):
                # Close a silent input stream before replying to a new visual
                # result. Never cancel speech already being recorded.
                reply = self.speech.queued
                await self.silence()
                self.speech.queued = reply
            if self.grounder and not self.verified:
                self.grounder.poll()
            if (self.status in ("ready", "guided", "applied") and not self.expires
                    and monotonic() - self.last_status > 2.5):
                self.announce("listening" if self.mic else "idle")
            if self.opts.mic and not self.mic and not self.verified:
                self.speech.stage = "opening"
                self.mic = asyncio.create_task(self.listen())
                self.announce("listening" if self.status in ("idle", "ready") else None)
        if monotonic() - self.last_event >= 1:
            self.announce()
        if not self.paint():
            await self.silence()

    async def run(self):
        from .companion_overlay import Overlay
        loop, wake = asyncio.get_running_loop(), asyncio.Event()
        self.inbox.notify = lambda: loop.call_soon_threadsafe(wake.set)
        if self.opts.stdio:
            threading.Thread(target=self.inbox.read, args=(sys.stdin.fileno(),),
                             daemon=True, name="SkyUse Live requests").start()
        timer = threading.Timer(self.opts.seconds, self.inbox.stop, ("time_limit",))
        timer.daemon = True
        try:
            if self.opts.ground:
                from .companion_guide import Grounder
                self.grounder = Grounder(self)
            initial = self.opts.text or ""
            if self.opts.provider and self.opts.decider == "skyuse" and lookup(initial) is None:
                self._decision()
            activate = self.opts.activate and not self.screen and not is_question(initial)
            if activate:
                await self.allow_focus()
            if self.inbox.reason:
                raise Halt(self.inbox.reason)
            self.hud = Overlay(self.opts)
            if self.screen:
                self.hud.update(self.target["bounds"], "ready", False)
                self.desktop.bind_indicator(self.hud.visible)
            args = dict(window=self.opts.window, goal="Assist within the shared window crop", activate=activate)
            if self.screen:
                args.update(goal="Observe the selected screen", access="observe")
            elif self.reader:
                args.update(goal="Locate a visible label in the selected window", access="observe")
            if self.opts.success_label:
                args["success_label"] = self.opts.success_label
            result = self.desktop.invoke("skyuse_start", **args)
            self.token = result["session"]
            self.lease = getattr(getattr(self.desktop, "session", self.desktop), "_input_owner", None)
            self.inbox.attach(self.desktop)
            self.check()
            timer.start()
            self.bind(result["stream"])
            self.announce("ready")
            while not self.verified:
                wake.clear()
                start = monotonic()
                await self.tick()
                remaining = max(.001, start + 1 / self.opts.fps - monotonic())
                if not self.verified:
                    signal = asyncio.create_task(wake.wait())
                    try:
                        active = self.job or self.mic
                        while remaining > 0:
                            done, _ = await asyncio.wait([signal, active] if active else [signal],
                                                         timeout=min(.1, remaining),
                                                         return_when=asyncio.FIRST_COMPLETED)
                            if done:
                                break
                            self.check()
                            remaining = start + 1 / self.opts.fps - monotonic()
                    finally:
                        signal.cancel()
            reason = "goal_verified"
        except Halt as exc:
            reason = self.inbox.reason or str(exc)
        except (KeyboardInterrupt, asyncio.CancelledError):
            reason = "interrupted"
        except Exception:
            reason = self.inbox.reason or "check_setup_and_window"
        finally:
            timer.cancel()
            self.scroll = self.scroll_candidate = None
            self.inbox.detach()
            if self.grounder:
                self.grounder.close()
                self.grounder = None
            if self.job:
                self.job.cancel()
                with suppress(Exception, asyncio.CancelledError):
                    await self.job
                self.collect()
            with suppress(Exception):
                await self.silence()
            self.speech.clear()
            if self.controller:
                self.controller.close()
                self.controller = None
            self.history.clear()
            self.clear_guide()
            self.advice = self.last_sample = None
            try:
                if self.watcher:
                    self.watcher.stop()
            finally:
                try:
                    if self.token and self.desktop.token == self.token:
                        self.desktop.invoke("skyuse_stop", session=self.token)
                finally:
                    if self.hud:
                        self.hud.close()
        return self.finish(reason)
