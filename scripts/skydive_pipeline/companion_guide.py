"""Opt-in local Freefall Guide, using only the explicitly shared SkyUse crop."""
from __future__ import annotations

import asyncio
import base64
import threading
import time

from skyuse_pilot import Halt, PLATFORM, Portal


class Grounder:
    """Track one explicit description on a preconfigured local endpoint. Never send input."""

    def __init__(self, live):
        from .config import Settings
        self.live = live
        self.endpoint = Settings.load().grounding  # Endpoint validates loopback-only HTTP
        if self.endpoint is None or getattr(self.endpoint, "remote", False):
            raise Halt("local_grounding_required")
        self.endpoint = self.endpoint.model_copy(update={"timeout_s": min(8, self.endpoint.timeout_s)})
        self.worker = self.result = self.jpeg = None
        self.dirty = True
        self.next_request = 0.
        self.closed = threading.Event()

    def close(self):
        self.closed.set()
        self.jpeg = None

    def crop(self):
        live = self.live
        if not live.state().get("foreground"):
            raise Halt("target_not_in_foreground")
        reply = live.desktop.invoke("skyuse_observe", session=live.token, region=live.opts.region,
                                    preview=True, timeout_ms=150)
        view = reply.get("preview") or {}
        if (not live.validate(reply["stream"]).get("foreground") or reply.get("error")
                or view.get("region") != live.opts.region or view.get("mimeType") != "image/jpeg"
                or not live.state().get("foreground")):
            raise Halt("no_current_crop")
        return base64.b64decode(reply["_preview_jpeg"], validate=True)

    def infer(self, jpeg):
        from .grounding import parse_box
        from .visual import locate_image
        try:
            if self.closed.is_set():
                return
            found = locate_image(self.endpoint, self.live.opts.ground, jpeg)
            if (not isinstance(found, dict) or set(found) != {"box"} and found != {"not_found": True}):
                raise ValueError()
            self.result = parse_box(found, self.live.opts.region)
        except Exception:
            self.result = False

    def poll(self):
        live = self.live
        if self.worker:
            if self.worker.is_alive():
                return
            self.worker = None
            image, self.jpeg = self.jpeg, None
            if self.result is False:
                raise Halt("local_grounding_unavailable")
            # A local prediction is never a click target. Retire a stale reply
            # even if the image changed only in a region our thumbnail missed.
            if self.dirty or self.crop() != image:
                self.dirty = True
            elif self.result:
                x, y, w, h = self.result
                live.point = (x + w // 2, y + h // 2)
                live.shape = ("highlight", (x, y), (x + w - 1, y + h - 1))
                live.announce("found")
            else:
                live.announce("searching")
        if self.dirty and time.monotonic() >= self.next_request:
            self.jpeg = self.crop()
            self.dirty = False
            self.next_request = time.monotonic() + .35
            self.worker = threading.Thread(target=self.infer, args=(self.jpeg,), daemon=True,
                                           name="SkyUse Live grounding")
            self.worker.start()


def project(frame, region, x, y):
    """Map a preview pixel centre into the original window, including odd scales."""
    if not (type(x) is int and type(y) is int and 0 <= x < frame.width and 0 <= y < frame.height):
        raise Halt("guide_outside_crop")
    return tuple(origin + (2 * v + 1) * extent // (2 * cap)
                 for origin, extent, v, cap in zip(region[:2], region[2:], (x, y), (frame.width, frame.height)))


def marker(frame, region, verb, args):
    """Legacy guide primitives. Do not advertise capabilities for richer tools."""
    def at(x, y):
        return project(frame, region, x, y)

    if verb == "arrow":
        start, end = at(args["x1"], args["y1"]), at(args["x2"], args["y2"])
        return end, ("arrow", start, end)
    if verb == "circle":
        cx, cy, r = args["x"], args["y"], args["r"]
        if type(r) is not int or r <= 0:
            raise Halt("guide_outside_crop")
        # A circle at the edge is clipped to the shared crop.
        a = at(max(0, cx - r), max(0, cy - r))
        b = at(min(frame.width - 1, cx + r), min(frame.height - 1, cy + r))
        return at(cx, cy), ("circle", a, b)
    if verb == "highlight":
        x, y, w, h = (args[key] for key in ("x", "y", "w", "h"))
        if any(type(n) is not int or n <= 0 for n in (w, h)):
            raise Halt("guide_outside_crop")
        a, b = at(x, y), at(x + w - 1, y + h - 1)
        return ((a[0] + b[0]) // 2, (a[1] + b[1]) // 2), ("highlight", a, b)
    if verb == "point_at":
        return at(args["x"], args["y"]), None
    raise Halt("unsupported_guide_command")


class Guide(Portal):
    """A first-class Guide turn. No code path from a model reply to an input command."""

    def __init__(self, desktop, options):
        super().__init__(desktop, options)
        self.mode = "guide"
        self.live = desktop.live

    def begin(self, result):
        if getattr(self.live, "screen", False) is not True:
            return super().begin(result)
        if self.options.live or not getattr(self.options, "whole_window", False):
            raise Halt("permission_changed")
        self.token = result["session"]
        self.check()
        state = self.live.validate(result["stream"])
        self.identity = self.reference(state)

    def check(self):
        if getattr(self.live, "screen", False) is not True:
            return super().check()
        if self.failure or self.verified:
            raise Halt(self.failure or "goal_already_reached")
        if self.options.live or self.token != self.live.token or self.desktop.token != self.token:
            raise Halt("permission_changed")
        self.live.check()

    async def dispatch(self, item):
        from freefall.commands import Command, parse_line
        self.check()
        name = item["cmd_id"]
        if (name in self.sent or name not in self.session.pending or self.session.stopping
                or item["mode"] != "guide" or item["seq"] != item["frame_seq"]):
            raise Halt("stale_command")
        self.sent.add(name)
        frame = next((f for first, f in self.frames if first <= item["frame_seq"] <= f.seq), None)
        if frame is None:
            raise Halt("stale_frame")
        cmd = parse_line(item["line"], width=frame.width, height=frame.height)
        if not isinstance(cmd, Command):
            raise Halt("unsupported_guide_command")
        verb, args = cmd.verb, cmd.args
        if verb in ("task", "done", "inspect"):
            return
        if verb == "wait":
            await asyncio.sleep(args["ms"] / 1000)
            return
        if verb == "clear":
            self.live.clear_guide()
            return
        if verb not in ("point_at", "say", "arrow", "circle", "highlight"):
            raise Halt("unsupported_guide_command")
        if self.capture().jpeg != frame.jpeg:
            raise Halt("stale_target")
        self.live.sample()
        if verb != "say":
            self.live.point, self.live.shape = marker(frame, self.options.region, verb, args)
        text = args.get("text" if verb == "say" else "label")
        if text:
            clean = " ".join(text.split())
            if clean and clean.isprintable():
                self.live.caption = clean[:240]
        self.live.expires = time.monotonic() + 15
        self.live.paint()

    async def run(self, cfg, app):
        from freefall.server.session import Session

        class GuideSession(Session):
            def brain(session, *args, **kwargs):
                from .studio_bound_planner import build_brain
                brain = build_brain(super().brain, session.cfg, *args, **kwargs)
                brain.hints.append("Show one thing at a time in this shared window crop. Use point X Y, "
                                   "circle, arrow or highlight. Give a short say line in the user's language. "
                                   "There is no input channel.")
                return brain

        self.started = time.monotonic()
        self.begin(self.desktop.invoke("skyuse_start", window=self.options.window))
        if self.options.success_label and self.check_label():
            return self.receipt("completed")
        s = self.session = self._new_session(GuideSession, cfg)
        try:
            await s.create(dict(platform=PLATFORM, capture="app", target_app=app, displays=[{"id": 1}],
                                mode="guide", modes=["guide"], drive_consent=False,
                                confirmations=True, app_notes=False))
            s.guide_history[:] = self.live.history
            self.capture()
            task = await s.start(self.options.text, provider=cfg.provider, user=True)
            job = s.job
            while not job.done() and not self.failure:
                await asyncio.wait([job], timeout=1 / self.options.fps)
                if not job.done() and not self.failure:
                    self.capture()
            if self.failure:
                return self.receipt("stopped", self.failure)
            await job
            status = await s.call("task_status", id=task["task_id"])
            self.live.history[:] = s.guide_history[-6:]
            return self.receipt(status.get("outcome") or "stopped")
        finally:
            await s.close()
            self.frames.clear()
