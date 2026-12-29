"""Connect the Freefall task loop to one explicitly shared SkyUse window or region."""
from __future__ import annotations

import argparse
import asyncio
import base64
from collections import deque
from contextlib import contextmanager
import json
from pathlib import Path
import re
import signal
import sys
import time

if __name__ == "__main__":
    # The core interpreter runs with -I and has no optional companion .pth.
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from skydive_pipeline import live_scope
from skydive_pipeline.local_commands import parse as local_commands

PLATFORM = {"win32": "windows", "darwin": "macos", "linux": "linux"}.get(sys.platform)
ALIASES = {"control": "ctrl", "return": "enter", "page_up": "pageup", "page_down": "pagedown",
           "option": "alt", "command": "cmd"}
WINDOW = re.compile(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,19}")


class Halt(Exception):
    """Only public reason codes. Never echo the prompt, a typed value, paths or model replies."""


def parse_step(cmd, preview, label):
    """Translate a validated action. All coordinates remain in preview space."""
    verb, a = cmd.verb, cmd.args
    if verb == "type":
        return dict(action="type", text=a["text"])
    if verb == "press":
        keys = [ALIASES.get(k, k) for k in a["keys"]]
        if PLATFORM == "macos":
            # The portable adapter's "ctrl" is the cross-platform shortcut
            # modifier, which is Command on macOS, never physical Control.
            if "ctrl" in keys:
                raise Halt("unsupported_control_key")
            keys = ["ctrl" if k == "cmd" else k for k in keys]
        return dict(action="key", key="+".join(keys))
    step = dict(via="preview", anchor=preview["anchor"], target=label,
                point=[a.get("x", a.get("x1")), a.get("y", a.get("y1"))])
    if verb == "click":
        verb = {("left", 1): "click", ("left", 2): "double", ("right", 1): "right"}.get((a["button"], a["count"]))
    elif verb == "drag":
        step["to"] = [a["x2"], a["y2"]]
    elif verb == "scroll":
        from freefall import instant
        if a["dx"] or not 0 < abs(a["dy"]) <= 12 * instant.NOTCH_PX:
            raise Halt("unsupported_scroll")
        # Freefall uses positive-down screen deltas. SkyUse posts positive-up wheel detents.
        ticks = max(1, round(abs(a["dy"]) / instant.NOTCH_PX))
        step["ticks"] = -ticks if a["dy"] > 0 else ticks
        verb = "wheel"
    if verb not in ("click", "right", "double", "move", "drag", "wheel"):
        raise Halt("unsupported_window_action")
    return dict(step, action=verb)


def local_plan(options):
    literal = getattr(options, "literal", None)
    if literal is not None:
        if not (options.studio_live and not options.provider and isinstance(literal, str)
                and literal.isprintable() and 1 <= len(literal) <= 1024):
            raise Halt("invalid_request")
        return [dict(action="type", text=literal)]
    if options.provider:
        return None
    try:
        # Config checks command syntax before an explicit whole window has
        # been looked up. Only the bound dimensions can be used for execution.
        return local_commands(options.text, options.region or ())
    except ValueError as exc:
        raise Halt(str(exc)) from None


def config(options):
    from skydive_pipeline.studio_bound_planner import local_config, request_target
    try:
        target = request_target(options)
        if target is not None:
            return local_config(target, live=options.live)
    except (TypeError, ValueError):
        raise Halt("local_profile_changed") from None
    if getattr(options, "studio_external", False):
        from skydive_pipeline.provider_service import cloud_config
        if (not options.allow_hosted or options.core_only or options.decider != "local"
                or getattr(options, "studio_live", False)):
            raise Halt("external_model_requires_allow_hosted")
        try:
            return cloud_config(options.provider, live=options.live)
        except (ValueError, OSError):
            raise Halt("provider_unavailable") from None
    if local_plan(options):
        return None
    if options.core_only:
        raise Halt("companion_required")
    from freefall.config import load_config
    from freefall.safety.egress import is_local
    if options.live and options.provider and options.provider.split(":")[0].lower() == "fake":
        raise Halt("scripted_planner_is_dry_run_only")
    cfg = load_config(overrides=dict(provider=options.provider or "fake:demo", decider=options.decider,
                                     dry_run=not options.live, drive_allowed=options.live, stt="off",
                                     pointer="", confirmations=True, risk_check="mutating",
                                     app_notes=False, log_sessions=False))
    if not options.allow_hosted and not (
        is_local("provider", cfg.provider, cfg) and is_local("decider", cfg.decider, cfg)
    ):
        raise Halt("external_model_requires_allow_hosted")
    cfg.ring_size = min(cfg.ring_size, 16)
    return cfg


class Portal:
    """Local transport for the unmodified command, consent and acknowledgement protocol."""

    def __init__(self, desktop, options):
        self.desktop = desktop
        self.options = options
        self.mode = "drive" if options.live else "dry-run"
        self.count = self.actions = self.applied = 0
        self.stale_replans = 0
        self.conditions = 0
        self.route = "planner" if options.provider else "instant"
        self.plan = []
        self.frames = deque(maxlen=16)
        self.failure = None
        self.sent = set()
        self.verified = self.uncertain = False
        self.last_frame = self.after_input = None
        self.token = self.identity = self.preview = self.lease = None
        self.session = None
        self.live_decider = None
        self.planner = None
        self.last_applied = None
        self.posted_scroll = None
        self.focus_field = None
        self.whole = False

    def _read_focus(self):
        from skydive_pipeline.companion_focus import read
        self.check()
        return read(getattr(self.desktop, "input_desktop", self.desktop), self.identity, self.options.region)

    def client_focus(self):
        """A focus report for Freefall's local safety check. No label, value or field ID."""
        if self.focus_field is None:
            self.focus_field = self._read_focus()
        if self.focus_field is not None:
            return {"role": self.focus_field.role}
        return None

    def check(self):
        if self.verified:
            raise Halt("goal_already_reached")
        if self.failure:
            raise Halt(self.failure)
        self.desktop.check()
        owner = getattr(self.desktop, "session", self.desktop)
        if not self.lease or getattr(owner, "_input_owner", None) is not self.lease or self.desktop.token != self.token:
            raise Halt("input_ownership_lost")

    @contextmanager
    def borrow_input(self):
        self.check()
        yield

    def begin(self, result):
        if result.get("stream", {}).get("read_only"):
            raise Halt("read_only_desktop")
        self.token = result["session"]
        self.lease = getattr(getattr(self.desktop, "session", self.desktop), "_input_owner", None)
        state = result["stream"]
        identity = self.reference(state)
        whole = getattr(self.options, "whole_window", False)
        if type(whole) is not bool:
            raise Halt("permission_changed")
        if whole:
            self._whole_consent(state)
            if self.options.region is None:
                self.options.region = [0, 0, *state["bounds"][2:]]
        live_scope.region(self.options.region, state["bounds"][2:], whole=whole)
        self.identity, self.whole = identity, whole

    def _whole_consent(self, state):
        # Live's trusted adapter has already checked its own window grant.
        # A screen guide has a separate read-only begin() and no Pilot grant.
        if getattr(self.options, "studio_live", False) is True:
            host = getattr(self.desktop, "live", None)
            opts = getattr(host, "opts", None)
            granted = (getattr(host, "token", None) == self.token and not getattr(host, "screen", False)
                       and getattr(opts, "whole_window", False) is True and opts.window == self.options.window
                       and opts.region == self.options.region)
        else:
            granted = getattr(self.options, "share_window", False) is True
        if (getattr(self.options, "whole_window", False) is not True
                or not granted
                or not WINDOW.fullmatch(state.get("window") or "") or state.get("is_screen")
                or getattr(self.desktop, "is_screen", False) or state.get("error") or state.get("stopped")
                or state.get("foreground") is not True or state.get("read_only") or state.get("requires_user_resume")
                or state.get("generation") is None):
            raise Halt("permission_changed")

    @contextmanager
    def _window_scope(self, allow=False):
        if not self.whole:
            yield
            return
        # Bind the temporary permission to the same window, generation and
        # bounds that were accepted on start, never to a replacement stream.
        live = getattr(self.desktop, "live", None) if getattr(self.options, "studio_live", False) else None
        state = live.state() if live is not None else self.desktop.invoke("skyuse_status", session=self.token)
        if self.reference(state) != self.identity:
            raise Halt("target_changed")
        self._whole_consent(state)
        live_scope.region(self.options.region, state["bounds"][2:], whole=True)
        self.check()
        if allow:
            with live_scope.permit_preview(state):
                yield
        else:
            yield

    def _verify_input(self, result):
        if type(self.after_input) is not int:
            raise Halt("missing_input_frame")
        if self.whole:
            # Native goal_region is intentionally crop-only. Check the exact
            # line on a later frame without exporting or authorizing a preview.
            if self.reference(result["stream"]) != self.identity:
                raise Halt("target_changed")
            self.check_label(self.after_input)
        else:
            self.confirmation(result, self.after_input)

    def confirmation(self, reply, after=None):
        if self.reference(reply["stream"]) != self.identity:
            raise Halt("target_changed")
        observed = reply.get("verification") or {}
        actual = observed.get("frame")
        if observed.get("matches", 0) > 1:
            raise Halt("ambiguous_goal_label")
        self.verified = (reply.get("goal_reached") is True and not reply.get("error")
                         and observed.get("matched") is True and observed.get("matches") == 1
                         and observed.get("source") in ("ocr", "controls") and type(actual) is int
                         and (after is None or actual > after))
        if reply.get("goal_reached") and not self.verified:
            raise Halt("unverified_label")

    def check_label(self, after=None):
        self.check()
        if self.options.success_label:
            reply = self.desktop.invoke("skyuse_observe", session=self.token, region=self.options.region,
                                        verify_goal=True, timeout_ms=150 if after is None else 900,
                                        **({"after_frame": after} if after is not None else {}))
            if "error" in reply or (after is None and not reply.get("verification")):
                raise Halt("goal_check_unavailable")
            self.confirmation(reply, after)
        return self.verified

    def reference(self, state):
        if state.get("window") != self.options.window or not state.get("foreground"):
            raise Halt("target_not_in_foreground")
        return (state["window"], state["generation"], tuple(state["bounds"]))

    def _crop(self):
        self.check()
        with self._window_scope(allow=True):
            data = self.desktop.invoke("skyuse_observe", session=self.token, preview=True,
                                       region=self.options.region, timeout_ms=150 if not self.count else 15)
        if self.reference(data["stream"]) != self.identity:
            raise Halt("target_changed")
        if self.whole:
            self._whole_consent(data["stream"])
        if data.get("error") or not isinstance(data.get("preview"), dict):
            raise Halt("no_current_crop")
        view = data["preview"]
        if (view.get("region") != self.options.region or view.get("mimeType") != "image/jpeg"
                or not all(type(view.get(k)) is int and 1 <= view[k] <= 1024 for k in ("width", "height"))
                or not isinstance(view.get("anchor"), str) or not re.fullmatch(r"[a-f0-9]{16}", view["anchor"])):
            raise Halt("invalid_crop")
        return data

    def capture(self):
        data = self._crop()
        view = data["preview"]
        jpeg = base64.b64decode(data["_preview_jpeg"], validate=True)
        s = self.session
        native = view.get("frame")
        if type(native) is not int or native < 0 or (self.last_frame is not None and native < self.last_frame):
            raise Halt("invalid_native_frame")
        if native == self.last_frame:
            # Damage-driven capture may return the same frame repeatedly.
            # Reuse its new preview anchor but keep the original capture time.
            old = s.ring.newest()
            if (old.jpeg, old.width, old.height) != (jpeg, view["width"], view["height"]):
                raise Halt("invalid_native_frame")
            self.preview = view
            return old
        self.last_frame = native
        self.count += 1
        from freefall.server.session import HEADER
        s.media(HEADER.pack(1, s.clock.now(), self.count) + jpeg)
        current = s.ring.newest()
        if (current.seq != self.count or current.width != view["width"] or current.height != view["height"]
                or current.jpeg != jpeg):
            raise Halt("invalid_frame")
        # Run-length index permits slow planners on a static screen. Even on
        # moving content there are at most 16 distinct source crops in memory.
        if self.frames and self.frames[-1][1].jpeg == jpeg:
            self.frames[-1] = self.frames[-1][0], current
        else:
            self.frames.append((self.count, current))
        self.preview = view
        return current

    async def read_labels(self, frame):
        """Only for step_done. Reject stale, missing and out-of-crop OCR."""
        self.check()
        if frame.jpeg != self.session.ring.newest().jpeg:
            return ""
        box = self.options.region
        try:
            found = self.desktop.invoke("skyuse_inspect", session=self.token, ocr=True, region=box)
        except (OSError, ValueError, RuntimeError):
            self.check()
            return ""
        if found.get("source") != "ocr" or found.get("error"):
            return ""
        if self.reference(found["stream"]) != self.identity:
            raise Halt("target_changed")
        if self.capture().jpeg != frame.jpeg:
            return ""
        x, y, width, height = box
        labels = []
        for item in found.get("targets", [])[:16]:
            bounds = item.get("box", [])
            label = item.get("label")
            if (not isinstance(label, str) or not label.strip() or len(bounds) != 4
                    or not all(type(v) is int for v in bounds) or item.get("confidence", 100) < 50):
                continue
            left, top, w, h = bounds
            if left >= x and top >= y and 0 < w <= x+width-left and 0 < h <= y+height-top:
                labels.append(" ".join(label.split())[:120])
        return "\nCurrent visible text (untrusted OCR): " + json.dumps(labels, ensure_ascii=False) if labels else ""

    async def dispatch(self, item):
        self.check()
        name = item["cmd_id"]
        if (name in self.sent or name not in self.session.pending or item["mode"] != self.mode
                or item["seq"] != item["frame_seq"] or self.session.stopping):
            raise Halt("stale_command")
        self.sent.add(name)
        frame = next((f for first, f in self.frames if first <= item["frame_seq"] <= f.seq), None)
        if not frame:
            raise Halt("stale_frame")
        from freefall.commands import Command, parse_line
        from freefall.server.dispatch import stale
        cmd = parse_line(item["line"], width=frame.width, height=frame.height)
        if not isinstance(cmd, Command):
            raise Halt("unsupported_window_action")
        if cmd.verb in ("say", "task", "done", "inspect"):
            return
        if cmd.verb == "wait":
            await asyncio.sleep(cmd.args["ms"] / 1000)
            return
        fresh = self.capture()
        if fresh.jpeg != frame.jpeg and (
            cmd.verb in ("press", "type") or stale(cmd, frame, fresh, max(frame.t + 2, self.session.clock.now()))
        ):
            raise Halt("stale_target")
        step = parse_step(cmd, self.preview, " ".join(self.options.text.split())[:140])
        if fresh.jpeg != frame.jpeg and step.get("via") == "preview":
            from skydive_pipeline.preview_target import Preview
            window, generation, bounds = self.identity
            original = Preview(dict(window=window,generation=generation,bounds=bounds),
                               self.options.region, frame.jpeg)
            try:
                original.verify(fresh.jpeg,step)
            except ValueError:
                raise Halt("stale_target") from None
        if self.options.live and self.options.provider and (
                step["action"] == "type" or step["action"] == "key" and self.focus_field is not None):
            if self.focus_field is None or self._read_focus() != self.focus_field:
                raise Halt("needs_input")
        self.check()
        verify = self.options.live and self.options.success_label
        self.uncertain = self.options.live
        result = self.desktop.invoke("skyuse_run", session=self.token, plan=[step], apply=self.options.live,
                                     **({"goal_region": self.options.region} if verify and not self.whole else {}))
        steps = result.get("steps", [])
        if self.options.live and len(steps) == 1 and steps[0].get("applied") is True:
            self.applied += 1
            self.last_applied = step["action"]
            self.after_input = steps[0].get("input_frame")
        if result.get("check_effect_before_retry") is False and not steps:
            self.uncertain = False
        if result.get("requires_user_resume"):
            raise Halt("manual_stop")
        if not self.uncertain and not steps and result.get("code") in ("preview_no_target","preview_changed"):
            raise Halt(result["code"])
        if result.get("requires_user_confirmation") or result.get("code") == "manual_action_required":
            raise Halt("needs_input")
        if (result.get("error") or result.get("stopped") or len(steps) != 1
                or steps[0].get("action") != step["action"] or steps[0].get("applied") is not self.options.live):
            raise Halt("action_unconfirmed_check_effect")
        self.uncertain = False
        self.record(step)
        if verify:
            self._verify_input(result)

    def record(self, step):
        if step["action"] != "wait_label":
            self.actions += 1
        if not self.options.live and len(self.plan) < 64:
            # A local dry-run receipt can be shared. Keep the action and geometry,
            # never the request, OCR, typed text, key values, frame or anchor.
            entry = {k: step[k] for k in ("action", "point", "to", "ticks") if k in step}
            if "text" in step:
                entry["characters"] = len(step["text"])
            self.plan.append(entry)

    def direct(self, plan):
        """One native plan. The engine validates all keys and checks permissions
        before posting the first action and remains armed across label waits."""
        self.check()
        live = self.options.live
        verify = live and self.options.success_label
        self.posted_scroll = None
        scroll = None
        if any(step["action"] == "wheel" for step in plan):
            if len(plan) != 1 or "point" not in plan[0] or plan != local_plan(self.options):
                raise Halt("invalid_local_sequence")
            # Use only the native anchor and dimensions. No image goes to a
            # planner. The adapter verifies the pixels and maps the center
            # back to the original crop, including scaled whole windows.
            region = tuple(self.options.region)
            data = self._crop()
            if any(data["stream"].get(k) for k in ("read_only", "error", "stopped", "requires_user_resume")):
                raise Halt("permission_changed")
            scroll = data["preview"]
            del data
            if tuple(scroll["region"]) != region:
                raise Halt("target_changed")
            if type(scroll.get("frame")) is not int or scroll["frame"] < 0:
                raise Halt("invalid_native_frame")
            self.count += 1
            ticks = plan[0]["ticks"]
            plan = [dict(action="wheel", ticks=ticks, via="preview", anchor=scroll["anchor"],
                         target="scroll up" if ticks > 0 else "scroll down",
                         point=[scroll["width"] // 2, scroll["height"] // 2])]
            self.check()
        with self._window_scope(allow=any(step["action"] == "wait_label" for step in plan)):
            self.uncertain = live
            result = self.desktop.invoke("skyuse_run", session=self.token, plan=plan, apply=live,
                                         **({"goal_region": self.options.region} if verify and not self.whole else {}))
        rows = result.get("steps", [])
        if result.get("check_effect_before_retry") is False and not rows:
            self.uncertain = False
            if scroll and result.get("code") in ("preview_no_target", "preview_changed"):
                return self.receipt("stopped", result["code"])
        for requested, row in zip(plan,rows):
            if row.get("action") != requested["action"]:
                raise Halt("action_unconfirmed_check_effect")
            if requested["action"] == "wait_label":
                if row.get("applied") is not False or (live and not (
                        row.get("matched") is True and row.get("matches") == 1 and row.get("source") == "ocr")):
                    raise Halt("unverified_label")
                if live:
                    self.conditions += 1
            elif row.get("applied") is not live:
                raise Halt("action_unconfirmed_check_effect")
            elif live:
                self.applied += 1
                self.after_input = row.get("input_frame")
            self.record(requested)
        if result.get("requires_user_resume"):
            raise Halt("manual_stop")
        if result.get("requires_user_confirmation") or result.get("code") == "manual_action_required":
            return self.receipt("needs_input","needs_input")
        if result.get("code") in ("label_timeout","label_ambiguous","label_uncertain","label_unavailable"):
            raise Halt(result["code"])
        if result.get("error") or result.get("stopped") or len(rows) != len(plan):
            raise Halt("action_unconfirmed_check_effect")
        self.uncertain = False
        if scroll and live:
            self.check()
            state = result.get("stream") or {}
            if (self.reference(state) != self.identity or tuple(self.options.region) != region
                    or any(state.get(k) for k in ("read_only", "error", "stopped", "requires_user_resume"))):
                raise Halt("target_changed")
        if verify:
            self._verify_input(result)
            if not self.verified and (self.whole or not self.check_label(self.after_input)):
                return self.receipt("unverified","goal_not_observed")
        if (scroll and live and rows[0].get("source") == "preview"
                and type(self.after_input) is int and self.after_input >= scroll["frame"]):
            # Only a confirmed single scroll can seed a later explicit request.
            # Keep the actual window-relative point, never a reusable anchor.
            point = rows[0].get("point")
            x, y, w, h = self.options.region
            if (type(point) is list and len(point) == 2 and all(type(i) is int for i in point)
                    and x <= point[0] < x + w and y <= point[1] < y + h):
                self.posted_scroll = (*point, ticks)
        return self.receipt("completed")

    async def send(self, message):
        if not isinstance(message, str):
            raise Halt("unexpected_media")
        event = json.loads(message)
        kind, data = event["type"], event["data"]
        if kind == "confirm.request":
            self.failure = "needs_input"
            self.session.resolve(data["confirm_id"], False)
        elif kind == "computer.safety.finished" and data.get("outcome") == "block":
            self.failure = self.failure or "blocked"
        elif kind == "error":
            code = data.get("code", "")
            self.failure = self.failure or (code if re.fullmatch("[a-z_]{1,48}", code) else "planner_error")
        elif kind == "computer.commands":
            for item in data["cmds"]:
                try:
                    await self.dispatch(item)
                except Halt as e:
                    # SessionBrain can discard the rest of this turn and ask
                    # the planner again. This applies only before any attempt
                    # to post this command, with the newer frame already in
                    # the ring. Never replay a command or hide a missing ack.
                    if (str(e) == "stale_target" and self.options.provider and not self.uncertain
                            and not self.failure and len(data["cmds"]) == 1
                            and self.session.ring.newest().seq > item["frame_seq"]):
                        self.stale_replans += 1
                        if self.planner is not None:
                            prefix = f"The last {self.last_applied} was applied. " if self.last_applied else ""
                            self.planner.feedback.append(
                                prefix + "The view changed before the NEXT action. That next action was not sent. "
                                "Continue from the current image, not the initial view."
                            )
                        self.session.resolve(item["cmd_id"], dict(ok=False, at=self.session.clock.now(),
                                                                 error="stale_target"))
                        return
                    self.failure = str(e)
                except Exception:
                    self.failure = "action_unconfirmed_check_effect"
                self.session.resolve(item["cmd_id"], dict(ok=self.failure is None, at=self.session.clock.now(),
                                                         error=self.failure))

    def receipt(self, outcome, reason=None):
        unknown = self.uncertain or (bool(self.applied) and not self.verified and outcome != "completed")
        return dict(outcome=outcome, mode=self.mode, frames=self.count, actions=self.actions, applied=self.applied,
                    route=self.route, conditions=self.conditions, stale_replans=self.stale_replans,
                    **({} if self.options.live else dict(plan=self.plan, plan_truncated=self.actions > len(self.plan))),
                    verified=self.verified, reason=reason, effect_unknown=unknown,
                    check_effect_before_retry=bool(self.applied or unknown),
                    elapsed_ms=round((time.monotonic()-self.started)*1000, 1))

    def _new_session(self, factory, cfg):
        # Live owns one binding across turns. Seed Freefall's per-session
        # cache before create() so every brain rechecks that exact binding.
        if getattr(self.options, "studio_live", False) and (cfg.decider == "skyuse") != (self.live_decider is not None):
            raise Halt("local_decision_changed")
        session = factory(cfg, ws=self)
        if self.live_decider is not None:
            session._skyuse_decider = self.live_decider
        return session

    async def run(self, cfg, app):
        self.started = time.monotonic()
        try:
            missing_region = self.options.region is None
            plan = local_plan(self.options)
            if plan:
                self.route = "local"
            else:
                from freefall import instant
                from skyuse_pilot_session import WindowSession
                if not self.options.provider and not instant.match(self.options.text, platform=PLATFORM, app=app):
                    raise Halt("provide_a_planner_for_this_task")
                s = self.session = self._new_session(WindowSession, cfg)
            # The classic goal is a single-line summary. Freefall receives the original request.
            goal = " ".join(self.options.text.split())[:600]
            if plan:
                goal = "Execute the explicit local commands within the chosen crop"
            label = self.options.success_label
            self.begin(self.desktop.invoke("skyuse_start", window=self.options.window, goal=goal,
                                           activate=self.options.activate, **({"success_label": label} if label else {})))
            if label and self.check_label():
                return self.receipt("completed")
            if plan:
                if missing_region:
                    plan = local_plan(self.options)
                return self.direct(plan)
            await s.create(dict(platform=PLATFORM, capture="app", target_app=app, displays=[{"id": 1}],
                                mode=self.mode, modes=["dry-run", "drive"], drive_consent=self.options.live,
                                confirmations=True, app_notes=False))
            self.capture()
            task = await s.start(self.options.text, user=True)
            job = s.job
            while not job.done() and not self.verified:
                done, _ = await asyncio.wait([job], timeout=1 / self.options.fps)
                if done or self.failure or self.verified:
                    break
                self.capture()
            if self.verified:
                return self.receipt("completed")
            if not self.failure:
                await job
                status = await s.call("task_status", id=task["task_id"])
                outcome = status.get("outcome") or "stopped"
            else:
                outcome = "needs_input" if self.failure == "needs_input" else "stopped"
            if label and self.options.live and outcome == "completed":
                if self.after_input is not None and self.check_label(self.after_input):
                    return self.receipt("completed")
                return self.receipt("unverified", "goal_not_observed")
        finally:
            if self.session is not None:
                await self.session.close()
            self.frames.clear()
        return self.receipt(outcome, self.failure)


def arguments(argv=None):
    p = argparse.ArgumentParser(prog="skyuse pilot", allow_abbrev=False,
        description="Use one shared SkyUse window or region. Dry-run unless --live is set.")
    p.add_argument("--core-only", action="store_true", help=argparse.SUPPRESS)
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--window", help="Window ID from skyuse windows.")
    target.add_argument("--app", help="Exact learned name or nickname with a single visible window. Never launches.")
    target.add_argument("--app-id", help="Exact learn find ID with a single visible window. Never launches.")
    area = p.add_mutually_exclusive_group(required=True)
    area.add_argument("--region", type=int, nargs=4, metavar=("X", "Y", "WIDTH", "HEIGHT"))
    area.add_argument("--whole-window", action="store_true", help="Use the entire selected window with --share-window.")
    p.add_argument("--share-window", action="store_true", help="Share this window for this task only.")
    p.add_argument("--text", required=True, help='Local example: Click "Name". Wait for "Ready". Type "Ada". '
                   'Also supports German commands, Freefall instant commands or a goal with --provider.')
    p.add_argument("--success-label", help="Stop on one exact visible line in the selected area. No repeated input.")
    p.add_argument("--provider", help="An explicit Freefall planner, e.g. ollama:model. Omit for direct commands.")
    p.add_argument("--studio-local-url", help=argparse.SUPPRESS)
    p.add_argument("--decider", default="local", help="local (offline), skyuse (configured local service), or Freefall spec.")
    p.add_argument("--live", action="store_true", help="Allow the guarded controller to send inputs to this window.")
    p.add_argument("--activate", action="store_true", help="Bring the selected window to the front, even in dry-run.")
    p.add_argument("--studio-external", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--allow-hosted", action="store_true", help="Allow this request and the selected area to reach external providers.")
    p.add_argument("--fps", type=int, default=8, help="Maximum periodic crop updates per second, 1 to 30. Default 8.")
    opts = p.parse_args(argv)
    if not 1 <= opts.fps <= 30 or not opts.text.strip() or len(opts.text) > 1024:
        p.error("Choose 1–30 fps and a non-empty task up to 1024 characters.")
    if opts.whole_window and not opts.share_window:
        p.error("Choose --share-window to use the entire selected window.")
    if opts.window is not None and not WINDOW.fullmatch(opts.window):
        p.error("Choose a window from skyuse windows.")
    if opts.app_id is not None and not re.fullmatch(r"[a-f0-9]{16}", opts.app_id):
        p.error("Use an exact application ID from skyuse learn find.")
    if opts.success_label is not None and (not opts.success_label.isprintable()
            or not 1 <= len(opts.success_label.strip()) <= 120 or len(opts.success_label) > 120):
        p.error("Use a single visible line of 1 to 120 characters.")
    return opts


def select_window(opts, desktop):
    """Resolve once before opening a stream. Never retarget an active job by nickname."""
    if opts.window:
        rows = desktop.invoke("skyuse_windows")["windows"]
        target = next((w for w in rows if w["window"] == opts.window), None)
    else:
        item = opts.app_id
        if opts.app is not None:
            from skydive_pipeline import learning
            found = learning.find(opts.app, limit=1)
            if not found["enabled"]:
                raise Halt("learning_not_enabled")
            if not found["unique"] or not found["matches"] or found["matches"][0]["score"] != 100:
                raise Halt("select_an_exact_learned_app")
            item = found["matches"][0]["id"]
        result = desktop.invoke("skyuse_windows", app_id=item)
        rows = result.get("windows", [])
        if len(rows) != 1 or result.get("matched_by") != "local_app_index" or result.get("error"):
            raise Halt("select_one_app_window_by_id")
        target = rows[0]
        opts.window = target["window"]
    if not target or not target["app"]:
        raise Halt("select_a_visible_window")
    if getattr(opts, "whole_window", False):
        if (not WINDOW.fullmatch(opts.window or "") or target.get("is_screen")
                or getattr(opts, "share_window", False) is not True):
            raise Halt("permission_changed")
        size = target["bounds"][2:]
        opts.region = list(live_scope.region([0, 0, *size], size, whole=True))
    return target


def main(argv=None):
    opts = arguments(argv)
    portal = None
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    try:
        from skydive_pipeline.studio_commands import supports_pilot
        if not supports_pilot(sys.platform):
            raise Halt("read_only_desktop")
        cfg = config(opts)
        from skyuse import Desktop
        with Desktop() as d:
            target = select_window(opts, d)
            if not opts.whole_window:
                live_scope.region(opts.region, target["bounds"][2:])
            portal = Portal(d, opts)
            result = asyncio.run(portal.run(cfg, target["app"]))
    except (KeyboardInterrupt, asyncio.CancelledError):
        result = dict(outcome="stopped", reason="interrupted")
    except Halt as e:
        result = dict(outcome="stopped", reason=str(e))
    except Exception as e:
        reason = "focus_denied" if str(e).startswith("Fenster nicht sicher aktivierbar.") else "check_setup_and_window"
        result = dict(outcome="stopped", reason=reason, error_type=type(e).__name__)
    if portal and hasattr(portal, "started") and "applied" not in result:
        result = {**portal.receipt("stopped", result["reason"]), **result}
    print(json.dumps(result, ensure_ascii=False))
    return int(result["outcome"] != "completed")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--report-owner"]:
        import os
        sys.argv.pop(1)
        print("skyuse-owner",os.getpid(),flush=True)
        if sys.stdin.buffer.read(1) != b"1":
            raise SystemExit(1)
    raise SystemExit(main())
