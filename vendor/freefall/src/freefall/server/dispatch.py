"""Per-run bridge from the streaming planner to an acknowledging client."""

import asyncio
import base64
import math
import os
import time
import uuid
from contextlib import suppress
from io import BytesIO

from PIL import Image
from .. import draw
from ..act.quartz import DryRunBackend
from ..act.events import sync_held
from ..act.executor import Executor, ExecResult
from ..brain.loop import NO_ACKNOWLEDGEMENT, STOPPED_BEFORE_SEND, Brain
from ..clock import ActionTiming
from ..commands import (
    COORD_VERBS,
    ELEMENT_REF_VERBS,
    ELEMENT_VERBS,
    GUIDE_VERBS,
    MAX_ACT_LINES,
    MUTATING,
    Command,
    describe_command,
    parse_line,
    visible_controls,
)
from ..elements import _clean_text
from ..open_links import SCHEME
from ..platforms import resolve_platform
from ..act.keys import normalize_key
from ..safety.gate import MODIFIER_KEYS, SafetyGate, _unside, presses_return, search_or_address_field
from ..tasks.routines import Recording


def target(cmd, frame):
    if cmd.verb in ELEMENT_REF_VERBS:
        el = cmd.args["element"]
        return dict(x=el["x"] + el["w"] // 2, y=el["y"] + el["h"] // 2, display=frame.meta.get("display", 0))
    if cmd.verb not in COORD_VERBS:
        return None
    a = cmd.args
    return dict(
        x=a.get("x", a.get("x1")),
        y=a.get("y", a.get("y1")),
        display=frame.meta.get("display", 0),
    )


CLIPBOARD_NOTICE = "I copied a picture to your clipboard. It replaced what you had copied before."

DRIVE_STOP_REASONS = {
    "off_target_app": "The action could not be bound to the shared app. Check its focus before continuing.",
    "unexpected_app": "The foreground app changed or is no longer known. Check the target before continuing.",
    "focus_changed": "The focused field changed. The submission was not sent.",
    "address_entry_already_acknowledged": "The app already acknowledged this entry. Check the field before retrying.",
}

# Windows Drive types one character per SendInput call with a 15 ms pause
# (keys.rs TYPE_GAP_MS, public #939, #1129): 1,000 characters take about 15 s,
# inside the 30 s the brain waits for a command. A longer line is refused here
# before it gets a command id, and the model is told to split it.
WINDOWS_DRIVE_TYPE_CHARS = 1_000


def type_too_long(cmd: Command, mode: str, platform: str | None) -> str | None:
    """The refusal for a Windows Drive `type` line over
    WINDOWS_DRIVE_TYPE_CHARS characters, else None."""
    if cmd.verb != "type" or mode != "drive" or resolve_platform(platform) != "windows":
        return None
    n = len(cmd.args.get("text", ""))
    if n <= WINDOWS_DRIVE_TYPE_CHARS:
        return None
    return (
        f"type of {n} characters refused: Windows Drive types at most {WINDOWS_DRIVE_TYPE_CHARS} "
        f"characters in one type line. Nothing was typed. Split the text into type lines of at most "
        f"{WINDOWS_DRIVE_TYPE_CHARS} characters each."
    )


def crop_png(frame, a):
    """`copy X Y W H`: that region of `frame` as a base64 PNG with its size,
    clipped to the frame, or None when nothing of it is inside."""
    try:
        img = Image.open(BytesIO(frame.jpeg))
        box = (max(0, a["x"]), max(0, a["y"]), min(img.width, a["x"] + a["w"]), min(img.height, a["y"] + a["h"]))
        if box[2] - box[0] < 2 or box[3] - box[1] < 2:
            return None
        crop = img.crop(box).convert("RGB")
        buf = BytesIO()
        crop.save(buf, "PNG")
    except Exception:
        return None
    return dict(png=base64.b64encode(buf.getvalue()).decode("ascii"), width=crop.width, height=crop.height)


# Coordinate lines that post no input and read the turn's own frame (the
# brain crops inspect's zoom from it before the client runs the line): a
# screen that changed since cannot make them act on the wrong thing.
READS_ITS_FRAME = frozenset({"inspect", "copy"})


def stale(cmd, frame, latest, now):
    if cmd.verb in ELEMENT_REF_VERBS:
        return False  # the client re-reads the element itself before acting
    if cmd.verb in READS_ITS_FRAME:
        return False  # posts no input; its zoom comes from the turn's own frame (public #938)
    if frame.meta.get("region_request") or latest is None:
        return False  # a user-selected crop stands on its own
    point = target(cmd, frame)
    if not point or latest is frame or now - frame.t <= 1.5:
        return False
    if (frame.width, frame.height, frame.meta.get("display")) != (
        latest.width,
        latest.height,
        latest.meta.get("display"),
    ):
        return True
    if frame.jpeg == latest.jpeg:
        return False
    x, y = point["x"], point["y"]
    u, v = cmd.args.get("x2", x), cmd.args.get("y2", y)
    box = (min(x, u) - 8, min(y, v) - 8, max(x, u) + 9, max(y, v) + 9)

    def pixels(f):
        with Image.open(BytesIO(f.jpeg)) as im:
            return im.crop(box).tobytes()

    return pixels(frame) != pixels(latest)


def _reported_name(name: str) -> str:
    """A client's held-key name as the gate names it: mouse_left -> mouse,
    ctrl -> control, alt -> option, win -> cmd, rightctrl -> control. A name
    normalize_key does not know stays as sent, lowercased."""
    k = name.strip().lower()
    if k.startswith("mouse"):
        return "mouse"
    return _unside(normalize_key(k) or k)


class WireGate(SafetyGate):
    def __init__(self, session, decider):
        self.s = session
        cfg = session.cfg
        live = session.mode != "dry-run"
        super().__init__(
            decider,
            live=live,
            confirm=self.ask,
            threshold=cfg.risk_threshold,
            timeout_s=cfg.risk_timeout_s,
            risk_confirm_on_failure=getattr(cfg, "risk_confirm_on_failure", False),
            # risk_check = "off" only applies to dry runs. In background and
            # drive mode, sends, deletes, purchases, payments and credentials
            # are always risk-checked, whatever the config file says; they ask
            # first unless the user turned confirmations off in the app.
            mode=cfg.risk_check if not live else "mutating",
            confirmations=getattr(session, "confirmations", True),
            platform=getattr(session, "platform", None),
            fast_path=cfg.risk_fast_path,
        )

        self.held = session.held
        self.line = session.typed_line

    def target_app(self):
        """The session's target app: element tables come from it only."""
        target = getattr(self.s, "target_app", None)
        return target if isinstance(target, str) else None

    def reported_held(self) -> set[str]:
        """Keys the client says are down (client.state `held`), named as the
        gate names them (mouse_left is the mouse). The Windows and Linux
        clients send ctrl, alt and win, the gate's rules say control, option
        and cmd, so each name goes through normalize_key and loses its side
        (rightctrl is control). A report the gate cannot read counts as every
        modifier held."""
        names = self.s.state.get("held") or []
        if not isinstance(names, list) or not all(isinstance(k, str) for k in names):
            return set(MODIFIER_KEYS)
        return {_reported_name(k) for k in names}

    # The gate's own held set holds only keys it approved; the client
    # reports what is really down. After a desync (a reconnect with cmd
    # still down, the set cleared on Paused or Listening) either can miss a
    # key, so a key either one holds counts: `press delete` under a reported
    # cmd asks like `press cmd+delete`.
    def held_keys(self, held=()):
        return super().held_keys(set(held) | self.reported_held())

    def mouse_held(self, held=()):
        return super().mouse_held(set(held) | self.reported_held())

    asked_cmd = None  # the last command the user was asked about
    expired_cmd = None

    async def ask(self, cmd, verdict):
        s = self.s
        self.asked_cmd = s.cmd_id
        key = uuid.uuid4().hex
        await s.label("Waiting for you")
        # A floor on the target names what the line lands on: `press space
        # (button "Delete selected")`, `press #2 (button "OK" in dialog ...)`.
        target = (
            verdict.reason.removeprefix("target is ").split("; risk ", 1)[0]
            if verdict.reason.startswith("target is ")
            else (verdict.reason.split("; risk ", 1)[0] if verdict.reason.startswith("the focused element") else "")
        )
        what = f"{cmd.raw} ({target})" if target else describe_command(cmd)
        # Credentials, a signature, a payment or a second send: say which, it
        # asks even with confirmations off.
        if verdict.force and verdict.reason != target:
            what += f" ({verdict.reason})"
        if self.held:
            what += " (held: " + ", ".join(sorted(self.held)) + ")"
        approved = await s.request(
            key,
            "confirm.request",
            60,
            confirm_id=key,
            cmd_id=s.cmd_id,
            summary=visible_controls(what),
            countdown_s=60,
        )
        self.expired_cmd = self.asked_cmd if approved is None else None
        await s.label("Working")
        return approved is True

    async def finalize(self, cmd, v):
        v = self.in_order_verdict(cmd, v)
        s = self.s
        await s.emit(
            "computer.safety.finished",
            cmd_id=s.cmd_id,
            outcome="block" if v.action == "deny" else v.action,
            risk=v.risk,
            reason=v.reason,
        )
        return await super().finalize(cmd, v)


class DryRunOnly(ValueError):
    """A scripted (fake:) planner asked to act outside dry-run."""

    MESSAGE = (
        "The Demo model is scripted and runs in dry-run only. "
        "Switch to Dry-run, or pick a real model for Background or Drive."
    )

    def __init__(self, message: str = MESSAGE):
        super().__init__(message)


# How the apps name each keyed vendor (Settings > Models).
VENDOR_NAMES = {
    "openrouter": "OpenRouter",
    "openai": "OpenAI",
    "azure": "Azure",
    "anthropic": "Anthropic",
    "gemini": "Gemini",
    "deepseek": "DeepSeek",
    "opencode-go": "OpenCode Go",
    "vercel": "Vercel AI Gateway",
    "typesafe": "Typesafe",
}


class MissingKey(ValueError):
    """The chosen model needs an API key that is not set (code `missing_key`).

    The message leads with "No key for <provider>." so it survives the Mac
    overlay's 40 characters."""

    def __init__(self, vendor: str, env: str, platform: str | None = None):
        """`platform`: the client's, from session.create (the Mac app sends none)."""
        self.vendor, self.env = vendor, env
        name = VENDOR_NAMES.get(vendor, vendor)
        if os.environ.get("FREEFALL_APP_KEYS") is not None:
            # Freefall.app started this brain (cli.APP_KEYS_ENV) and strips
            # inherited keys from it: a variable would never reach it.
            super().__init__(f"No key for {name}. Paste it in Settings > Models.")
        elif platform == "windows":
            # The Windows client has no settings screen. The brain keeps the
            # user's environment, and setx keeps the key for every later start.
            super().__init__(f"No key for {name}. Set {env} in your environment, then restart SkyUse.")
        elif platform == "linux":
            super().__init__(f"No key for {name}. Set {env} in your environment, then start SkyUse from that terminal.")
        else:
            super().__init__(f"No key for {name}. Add it in Settings > Models, or export {env}=<your key>.")


SCRIPTED_VENDORS = {"fake"}


def scripted(spec: str | None) -> bool:
    """True for providers that replay a fixed script instead of looking at the screen."""
    return (spec or "").partition(":")[0].strip().lower() in SCRIPTED_VENDORS


class WireSink(Executor):
    def __init__(self, session, scripted=False):
        super().__init__(DryRunBackend(), session.clock)
        self.s = session
        # Set when a scripted planner drives this sink: its lines never leave dry-run.
        self.scripted = scripted
        self.browser = None
        self.clipboard_said = False
        # The brain's stop check (SessionBrain sets it): asked again after the
        # last await before a line is posted.
        self.stopping = lambda: False
        self.releasing = lambda: False
        # Drive waits for a fresh report of the expected app before typing.
        # Recheck the destination after the last await as well.
        self.keys_elsewhere = None
        self.opened = lambda result: None
        self._turn = 0
        self._planned_app = self._before_app = self._before_field = None
        self._opened = self._previous_edit = None

    def _front(self):
        state = self.s.state
        name, bundle = state.get("frontmost_app"), state.get("frontmost_bundle")
        if not isinstance(name, str) or not name.strip():
            return None
        return name.strip().casefold(), bundle if isinstance(bundle, str) else None

    def _field(self):
        raw = self.s.state.get("ax_focus")
        if isinstance(raw, dict):
            return SessionBrain._focus_element(raw)
        return None

    def begin_turn(self, turn):
        # A fresh observation may legitimately show a different app. Within
        # one model reply, only an acknowledged open can name a new target.
        self._turn = turn
        self._planned_app = self._front()

    def before_gate(self, cmd):
        self._before_app = self._front()
        self._before_field = self._field() if cmd.verb == "type" or presses_return(cmd) else None

    def _destination_error(self, cmd):
        """Check again after the last await. Never infer permission from a similar name."""
        if self.s.mode != "drive" or self.releasing() or cmd.verb == "copy":
            return None
        if cmd.verb not in MUTATING and cmd.verb != "move":
            return None
        target = self.s.target_app.strip().casefold() if self.s.private_capture else None
        now = self._front()
        if cmd.verb == "open":
            name = cmd.args["text"].strip()
            if target and not SCHEME.match(name) and name.casefold() != target:
                return "off_target_app"
            return None
        # A private client omits the foreground name when another app is
        # frontmost. A window adapter without client.state checks its own
        # binding and has no foreground reports to contradict it.
        if target and ((now and now[0] != target) or (not now and self.s.state_t > 0)):
            return "off_target_app"
        if self._opened:
            if not now or now[0] != self._opened:
                return "unexpected_app"
            self._opened, self._planned_app = None, now
        else:
            for previous in (self._planned_app, self._before_app):
                if previous and (not now or previous[0] != now[0] or (previous[1] and previous[1] != now[1])):
                    return "unexpected_app"
        # A late focus change can arrive while the Working label goes out,
        # even after a successful address-field check or user confirmation.
        submit = presses_return(cmd) or (cmd.verb == "type" and any(c in cmd.args["text"] for c in "\r\n"))
        if submit and self._before_field and self._before_field != self._field():
            return "focus_changed"
        return None

    def _address_edit(self, cmd):
        """Only adjacent planner turns editing a known, unchanged search or address field."""
        field = self._before_field
        if (
            self.s.mode != "drive" or not self._turn or cmd.verb != "type" or not field
            or field.get("dialog") or self.held.keys or self.held.button or self.s.state.get("held")
        ):
            return None
        front = self._front()
        if front and self._field() == field and search_or_address_field(field) and cmd.args["text"].isprintable():
            return front, field, cmd.args["text"]
        return None

    async def _page(self, cmd, frame):
        from ..act.browser import BrowserLaneError

        s = self.s
        if self.browser is None:
            return ExecResult(cmd, error="browser: the dedicated browser session is unavailable")
        if cmd.verb == "done":
            # A planner may have been thinking while the tab changed.
            # This verifies the grant only. It cannot prove a site effect.
            try:
                await self.browser.check_current(lambda: self.stopping() or s.frame_hold(frame) is not None)
            except BrowserLaneError as exc:
                return ExecResult(cmd, error=str(exc))
        if cmd.verb == "say":
            await s.emit("say", text=cmd.args["text"])
        if cmd.verb in {"say", "wait", "done"}:
            return await super().execute(cmd, frame)
        if cmd.verb not in ELEMENT_VERBS:
            return ExecResult(cmd, error="browser: only authorized page controls are available")
        s.validate_mode(s.wire_mode)
        await s.label("Working")
        if self.stopping():
            return ExecResult(cmd, error=STOPPED_BEFORE_SEND)

        def stopped():
            return self.stopping() or s.frame_hold(frame) is not None

        try:
            if s.mode != "dry-run":
                # Never replay an OS undo against a DOM-only action.
                s.journal.clear()
            sent = await self.browser.act(cmd, frame, stopped)
        except BrowserLaneError as exc:
            return ExecResult(cmd, error=str(exc))
        now = s.clock.now()
        if sent:
            s.sent_cmd_id = s.cmd_id
            s.acted.append((now, cmd.verb, cmd.verb))
        return ExecResult(cmd, posted_t=now, observed={"via": "page", "dispatched": sent})

    async def execute(self, cmd, frame):
        s = self.s
        if self.scripted and not s.scripted_ok(s.mode):
            return ExecResult(cmd, error="dry_run_only")
        if s.mode == "guide" and cmd.verb not in GUIDE_VERBS:
            # The brain refuses these first; this holds even if a caller skips it.
            return ExecResult(cmd, error="guide_mode: Guide never acts")
        el = cmd.args.get("element")
        if (self.browser is not None or getattr(s, "_browser_lane", None) is not None
                or (isinstance(el, dict) and el.get("source") == "page")):
            # Never resolve a browser id through the native wire client.
            return await self._page(cmd, frame)
        if cmd.verb == "say":
            await s.emit("say", text=cmd.args["text"])
        if cmd.verb == "data":
            # Checked and merged by the brain (extract.py). It is shown with
            # Copy and Save; nothing is posted, so no command goes out.
            await s.emit("data.result", format=cmd.args["format"], text=cmd.args["result"], rows=cmd.args["rows"])
            return ExecResult(cmd, posted_t=s.clock.now())
        if cmd.verb == "task":
            await s.publish_tasks()
        if s.local:
            s.sent_cmd_id = s.cmd_id  # runs here, in the brain: not withdrawn
            res = await super().execute(cmd, frame)
            if cmd.verb == "scroll" and res.error is None:
                s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
            return res
        s.validate_mode(s.wire_mode)
        multi = "display_count" in frame.meta
        latest = s.ring.newest_for_display(frame.meta["display"]) if multi else s.ring.newest()
        if (multi and latest is None) or stale(cmd, frame, latest, s.clock.now()):
            return ExecResult(cmd, error="stale_target")
        if self.keys_elsewhere is not None and await self.keys_elsewhere(cmd):
            # Drive: another app is in front of the one this task types into
            # (it took focus, or the app opened is still launching). Never
            # posted: the keys would land in that app.
            return ExecResult(cmd, error="stale_target")
        if cmd.verb == "inspect":
            await s.emit(
                "ink.draw",
                shape="rect",
                params=cmd.args,
                color="#4285ff",
                ttl_ms=1200,
                **({"frame_seq": frame.seq} if frame.seq else {}),
            )
        item = dict(
            cmd_id=s.cmd_id,
            line=cmd.raw,
            seq=frame.seq,
            frame_seq=frame.seq,
            mode=s.wire_mode,
        )
        if point := target(cmd, frame):
            item["target"] = point
        if cmd.verb == "copy":
            # The picture is cut from the frame the model looked at, so it is
            # exactly what it asked for and nothing the client did not send.
            image = crop_png(frame, cmd.args)
            if image is None:
                return ExecResult(cmd, error="bad_command: nothing to copy in that region")
            item["image"] = image
        if cmd.verb in ELEMENT_REF_VERBS:
            if cmd.args.get("table") is None:
                return ExecResult(cmd, error="no element table")
            # The client resolves #N in this table and re-reads the element.
            item["element"] = dict(table=cmd.args["table"], n=cmd.args["el"])
            if cmd.args.get("ax_only"):
                # The line took the gate's fast path: no click or keys at the
                # element's centre if AX focus fails (ax_focus_failed).
                item["ax_only"] = True
        if cmd.args.get("confirmed"):
            # The user said yes to this line: the client types into a
            # password field only then.
            item["confirmed"] = True
        decided = s.clock.now()
        await s.label("Working")
        if self.stopping():
            # A stop or interrupt landed while the label went out: post nothing.
            return ExecResult(cmd, error=STOPPED_BEFORE_SEND)
        if cmd.verb != "release" and not self.releasing() and s.frame_hold(frame) is not None:
            # A hold can arrive during the gate, confirmation or label. Even
            # after recovery this line still belongs to its pre-hold frame.
            return ExecResult(cmd, error=s.held_message())
        if error := self._destination_error(cmd):
            return ExecResult(cmd, error=error)
        edit = self._address_edit(cmd)
        if edit and self._previous_edit == (self._turn - 1, edit):
            return ExecResult(cmd, error="address_entry_already_acknowledged")
        if cmd.verb in MUTATING and s.mode != "dry-run" and not s.undoing:
            # A new acting line replaces the older edit as the undo candidate
            # up front: a failed or lost acknowledgement may still have posted.
            s.journal.clear()
        s.sent_cmd_id = s.cmd_id
        reply = await s.request(s.cmd_id, "computer.commands", 30, cmds=[item])
        if reply is None:
            # Sent, and the app never answered: it may have run. The planner is
            # told that, not "it failed", so it checks the screen instead of
            # repeating a click that already happened.
            return ExecResult(cmd, error=NO_ACKNOWLEDGEMENT)
        if not isinstance(reply, dict) or reply.get("ok") is not True:
            error = reply.get("error") if isinstance(reply, dict) else None
            return ExecResult(cmd, error=error or "refused by the app")
        if cmd.verb in MUTATING:
            # Only an acknowledged insertion can suppress a retry. A Tab,
            # click, replacement shortcut or any other edit clears it.
            self._previous_edit = (self._turn, edit) if edit else None
            acked = s.clock.now()
            s.acted.append((acked, cmd.verb, cmd.raw))
            s.action_times.append(
                dict(
                    line=cmd.raw,
                    frame_t=frame.t,
                    decided_t=decided,
                    posted_t=client_to_session(
                        reply.get("at"),
                        (s.ring.newest_for_display(frame.meta["display"]) if multi else s.ring.newest()) or frame,
                    ),
                    acked_t=acked,
                )
            )
            if s.mode != "dry-run" and not s.undoing:
                observed = reply.get("observed")
                via = observed.get("via") if isinstance(observed, dict) else None
                s.note_action(cmd, via)
        if cmd.verb == "menu_list":
            observed = reply.get("observed")
            return ExecResult(cmd, posted_t=s.clock.now(), observed=observed if isinstance(observed, dict) else {})
        if cmd.verb == "copy" and s.mode != "dry-run" and not self.clipboard_said:
            # The picture replaced whatever the user had copied: say so, once per task.
            self.clipboard_said = True
            await s.emit("say", text=CLIPBOARD_NOTICE)
        if cmd.verb == "scroll":  # "again" / "a little more" repeat it (instant.py)
            s.last_scroll = (s.clock.now(), cmd.args["dx"], cmd.args["dy"])
        at = reply.get("at")
        client_t = (
            float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and math.isfinite(at) else None
        )
        result = ExecResult(cmd, posted_t=s.clock.now(), posted_client_t=client_t)
        observed = reply.get("observed")
        if cmd.verb == "open" and isinstance(observed, dict) and observed.get("open") in OPEN_KINDS:
            result.opened_kind = observed["open"]
        if cmd.verb == "open" and s.mode == "drive":
            self._opened = None
            display = observed.get("opened_app") if isinstance(observed, dict) else None
            if isinstance(display, str) and display.isprintable() and len(display) <= 256:
                result.opened_app = display
            if result.opened_kind == "app" and (self._before_app or self._front()):
                self._opened = (result.opened_app or cmd.args["text"]).strip().casefold()
        if cmd.verb == "open" and s.mode in ("background", "drive") and isinstance(observed, dict):
            window = observed.get("window")
            if result.opened_kind == "app" and isinstance(window, str) and window in OPEN_WINDOW_HIDDEN:
                result.window = window
        if cmd.verb == "open":
            self.opened(result)
        return result


# Where an opened app's window can be when the frame cannot show it (the
# app client's `open` result, observed.window): the only values kept.
OPEN_WINDOW_HIDDEN = ("other_display", "covered")


# Client refusals the planner can work around. Nothing was posted for any of
# them, so another turn is safe. A safety denial, a failed post or anything
# unknown still stops the task, and so does every refusal in Drive mode, where
# the real pointer and keyboard are in play.
# What a client's `observed.open` may say an `open` opened (docs/PROTOCOL.md).
OPEN_KINDS = frozenset({"app", "folder", "url", "draft"})

RECOVERY_HINTS = {
    "no_target_app": 'no app is receiving input yet. Write open "App name" for the app you need, or click '
    "inside one of its windows first; system-wide shortcuts such as Spotlight do not work here.",
    "open_not_found": "app or folder unavailable. Use the exact app name or an app that is already open. "
    "On macOS, an explicit .app must be directly in /Applications, /System/Applications, "
    "their Utilities folders or ~/Applications.",
    "off_target_app": "this session is limited to one app, so another app or a folder cannot be opened. Do the "
    "task inside the shared app, or tell the user with say what you need them to share.",
    "element_disabled": "that element is disabled right now. Look at the screenshot for what must happen first.",
    "off_target_element": "that element is not in the app you are working in. Use the elements listed this turn.",
    "menu_not_found": "the app's menu bar has no item with that name. Use one of the closest names the app reports, "
    "or a keyboard shortcut.",
    "menu_disabled": "that menu item is greyed out right now. Look at the screenshot for what must happen first "
    "(select something, open a document).",
    "menu_submenu": "that is a submenu, not an item. Add one of its items to the path.",
    "background_focus": "focusing that element would bring its app to the front, which Background mode never "
    "does. Click it by its position, or type into it with type #N; for a password field, click it, then type "
    '(type "text", not type #N); if it really needs focus, say so with say and ask the user to switch to Drive '
    "mode.",
    # Windows, Background mode: refused before anything was sent to the app.
    "uia": "the effect of this UI Automation action is uncertain. Inspect the new frame and element list. "
    "Do not repeat or submit unless the effect can be ruled out.",
    "element_no_text": "that element cannot accept text. Check the latest element table for an editable control.",
    "element_no_press": "that control has no press action, so nothing was pressed. Click it by its position, use "
    "another listed element that leads to the same place, or say so with say.",
    "element_read_only": "that field cannot be written to, so nothing was typed. Look for another way to change it, "
    "or say so with say.",
    "background_drag": "the mouse button cannot be held down in Background mode on Windows, so nothing was drawn, "
    "selected or moved. Use the listed elements, menus or single keys instead, or say so with say.",
}
# The Windows client says these as bad_command, before it sends anything.
WINDOWS_REFUSALS = {
    "bad_command: element takes no text": "element_no_text",
    "bad_command: element has no press action": "element_no_press",
    "bad_command: the field is read-only": "element_read_only",
    "bad_command: could not read the current field value": "element_read_only",
    "bad_command: no point for the click": "background_drag",
}
# Refusals whose detail helps the planner retry (menu_not_found: the closest
# names). The detail is the app's own menu text: kept short and marked untrusted.
DETAIL_ERRORS = {"menu_not_found", "menu_disabled", "menu_submenu"}
MAX_ERROR_DETAIL = 300
MAX_RECOVERIES = 2  # refusals in a row before the task stops
FOCUS_REPORT_LAG_S = 1.2  # a client.state this long after a focus move reflects it


def _cmd_serial(cmd_id) -> int:
    """c_000000000012 -> 12; 0 for anything else (no command run yet)."""
    if isinstance(cmd_id, str) and cmd_id.startswith("c_") and cmd_id[2:].isdigit() and len(cmd_id) <= 24:
        return int(cmd_id[2:])
    return 0


# The Linux background client refuses pointer and key lines and posts
# nothing (#2113). Its error is a generic bad_command, so match the refusal
# itself, not the code: other bad_command errors still stop the task.
LINUX_BACKGROUND_REFUSAL = "bad_command: background mode on Linux acts on elements only"
LINUX_BACKGROUND_RECOVERY = (
    "background mode on Linux acts on elements only. Use press #N or type #N from this "
    "turn's element list; clicks, coordinates, focus and key presses (including press return) are refused "
    "here and need Drive mode. If the page needs a key no element can send, say so with say."
)


LINUX_BACKGROUND_FOCUS_RECOVERY = (
    "focusing that element would bring its app to the front, which Background mode never does, and "
    "clicks and coordinates are refused on Linux too. Type into it with type #N, or press #N on a "
    "control that is not a text field; if it really needs focus, say so with say and ask the user "
    "to switch to Drive mode."
)


def recoverable(error, mode, platform=None):
    """The planner hint for a client refusal it may recover from, else None."""
    if not isinstance(error, str) or mode not in ("background", "dry-run"):
        return None
    if error.startswith(LINUX_BACKGROUND_REFUSAL):
        return LINUX_BACKGROUND_RECOVERY
    code = next((code for text, code in WINDOWS_REFUSALS.items() if error.startswith(text)), error.split(":")[0])
    if code.strip() == "background_focus" and mode == "background" and platform == "linux":
        return LINUX_BACKGROUND_FOCUS_RECOVERY
    if code.strip() == "uia" and not error.startswith(("uia: act:", "uia: action:", "uia: resolve:")):
        return None
    return RECOVERY_HINTS.get(code.strip())


def in_parts(cmd):
    """The Windows app sends these as several messages and looks for another
    window over the point before each, so a refused one may be half done. A
    text with a Return or Tab in it may be sent the same way."""
    return (
        cmd.verb in ("click", "double", "drag")
        or (cmd.verb == "scroll" and cmd.args["dx"] and cmd.args["dy"])
        or (cmd.verb == "type" and any(c in cmd.args["text"] for c in "\n\r\t"))
    )


def covered(error, cmd, session):
    """The feedback for a Background line the Windows app refused because
    another window is in front there, else None. Not for a drag, which may have
    let go in the wrong place. The Mac app says "off_target_window: ..." for other causes."""
    if error != "off_target_window" or session.mode != "background" or session.platform != "windows":
        return None
    if cmd.verb == "drag":
        return None
    instead = (
        "Use a listed element (press #N, type #N) where there is one: that works behind other windows. "
        "If there is none, ask the user with say to bring the window back."
    )
    if in_parts(cmd):
        return (
            f"{cmd.raw} was refused: another window is over that place. It may have been partly done, so look at "
            f"the new screenshot before you try again. {instead}"
        )
    return f"{cmd.raw} did not run: another window is in front there, or the app's window is minimized. {instead}"


def held_back(error, session, frame):
    """A line that did not run because the client holds its pictures: the brain
    kept it, or the client refused it while the window was out of view."""
    return isinstance(error, str) and (
        error.startswith("held:")
        or (error in ("stale_target", "off_target_window") and session.frame_hold(frame) is not None)
    )


def posted_nothing(error, cmd, session):
    """A refusal after which the app has surely done nothing. Not for a place
    that changed while the model thought (stale_target): three of those in a
    row, beside a blinking caret, must not end the task as refused."""
    if isinstance(error, str) and error.startswith("uia:"):
        return False
    if error == "off_target_window" and in_parts(cmd):
        return False
    return held_back(error, session, None) or bool(covered(error, cmd, session) or recoverable(error, session.mode, session.platform))


def client_to_session(at, frame):
    """A client-clock time on the session clock, offset by the newest frame
    (its client timestamp vs when it reached the brain; on loopback the
    upload time, a few ms, is the error). None without both."""
    client_ts = frame.meta.get("client_ts") if frame is not None else None
    if not isinstance(at, (int, float)) or not isinstance(client_ts, (int, float)):
        return None
    return at + (frame.t - client_ts)


class SessionBrain(Brain):
    executor: WireSink
    recording: Recording | None = None
    _recoveries = 0
    _refused_line = None  # the last action line, when the client refused it
    stops_on_refused_line = False  # _dispatch below stops or recovers on each line

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.browser = getattr(self.executor, "browser", None)
        if isinstance(self.executor, WireSink):
            self.executor.stopping = self._stopping
            self.executor.releasing = lambda: self._releasing
            self.executor.keys_elsewhere = self.keys_elsewhere
            self.executor.opened = self._key_app_opened

    def _may_have_sent(self, cmd, error):
        """A line the Windows app refused for another window in front, after
        it may have sent part of it (a Return in a typed text can have gone
        out): a send in it counts as sent, so the next send there asks."""
        if super()._may_have_sent(cmd, error) or (isinstance(error, str) and error.startswith("uia:")):
            return True
        return bool(covered(error, cmd, self.executor.s)) and in_parts(cmd)

    def frontmost_app(self):
        """The client's last report (client.state); None in Private mode when
        another app is in front, or before the first report."""
        name = self.executor.s.state.get("frontmost_app")
        return name if isinstance(name, str) else None

    def notes_app(self):
        """The target app when the session has one (input goes only there),
        else the app the client reports in front."""
        return self.executor.s.target_app or self.frontmost_app()

    def _clarification_can_act(self) -> bool:
        # The session may have switched to Dry-run or Guide after the question
        # was asked: those modes never send an action.
        return super()._clarification_can_act() and self.executor.s.mode in ("background", "drive")

    async def _present_question(self, question, point_cmd, frame, confidence=None):
        """Ask over the wire: a say event speaks the question, and a point
        command flies the overlay to the candidate and is acknowledged before
        the question pauses, so History records the point with its confidence."""
        s = self.executor.s
        self.print(f'say: "{question}"')
        self.said.append(question)
        await s.emit("say", text=question)
        if point_cmd is None or frame is None or self.browser is not None:
            return
        if point_cmd.verb == "point_at":
            point_cmd = self._snap(point_cmd)
        cmd_id = s.cmd_id
        if not cmd_id:
            s.serial += 1
            cmd_id = s.cmd_id = f"c_{s.serial:012d}"
        item = dict(cmd_id=cmd_id, line=point_cmd.raw, seq=frame.seq, frame_seq=frame.seq, mode=s.mode)
        if point := target(point_cmd, frame):
            item["target"] = point
        if point_cmd.verb in ELEMENT_REF_VERBS:
            if point_cmd.args.get("table") is None:
                return
            item["element"] = dict(table=point_cmd.args["table"], n=point_cmd.args["el"])
        await s.request(cmd_id, "computer.commands", 5, cmds=[item])
        if confidence is not None:
            await s.emit(
                "clock.report",
                cmd_id=cmd_id,
                obs=None,
                net=None,
                inf=None,
                line=None,
                disp=None,
                app=None,
                fb=None,
                confidence=confidence,
            )

    def clicks_keep_app(self):
        """Keys go to the target's process whatever a click hits: Background
        mode with a target app, or Private capture (Drive posts keys to the
        target's pid there). In Drive with Screen capture, or without a
        target, keys follow the app in front or the app last pointed at, and a
        click on a covered part of a window moves them."""
        s = self.executor.s
        return bool(s.target_app) and (s.mode == "background" or bool(s.private_capture))

    async def front_bundle(self):
        """The bundle id the client reports for the app input goes to
        (client.state `frontmost_bundle`: in Private mode the target's, only
        while it is in front). Trusted only from a report whose focus was read
        after the last command this session sent finished (`after_cmd` is that
        command): an older one may name Notes while a scroll since sent keys
        to Slack (a move or scroll does not mark focus as moved). No report
        that fresh: None, and Return asks."""
        s = self.executor.s
        bundle = s.state.get("frontmost_bundle")
        if not isinstance(bundle, str) or len(bundle) > 255 or self.client_focus() is None:
            return None
        focus = s.state.get("ax_focus")
        if not isinstance(focus, dict) or _cmd_serial(focus.get("after_cmd")) != s.serial:
            return None
        return bundle

    def _note_focus_moved(self):
        if self._keys_refused:
            # keys_elsewhere refused the line: it was never posted, so focus
            # did not move, and no client report will ever name its id.
            self._keys_refused = False
            return
        # Kept on the session, not this brain: each task (and each Insert)
        # gets a new brain, and the client's report may predate any of them.
        super()._note_focus_moved()
        s = self.executor.s
        s.focus_moved_t = self._focus_moved_t
        s.focus_moved_serial = s.serial

    def client_focus(self):
        """The focused element of the target app (the frontmost app without
        one) from the client's last client.state `ax_focus`: {role, title,
        context?}, where context is the title and text of the dialog around
        it. Untrusted app text, read only by the safety gate.

        None when the report may predate the last line that moved focus.
        `after_cmd` names the last command the client had run when it started
        reading focus; a focus-moving line with a later id makes the report
        stale however recently it arrived (a slow read reports old focus).
        A report without `after_cmd` counts only before any line moved focus.
        Also, a report counts only once it arrived FOCUS_REPORT_LAG_S after
        that line ran."""
        s = self.executor.s
        if getattr(s, "state_t", 0.0) < getattr(s, "focus_moved_t", 0.0) + FOCUS_REPORT_LAG_S:
            return None
        f = s.state.get("ax_focus")
        if not isinstance(f, dict):
            return None
        after = _cmd_serial(f.get("after_cmd"))
        if after < getattr(s, "focus_moved_serial", 0) or after > s.serial:
            # Older than the last focus move, or naming a command this
            # session never sent (c_999999999999): not a report to trust.
            return None
        return self._focus_element(f)

    def _bar_app(self):
        return (self.executor.s.target_app, self.frontmost_app())

    def _bar_check(self, recorded):
        # The previous report remains valid only for the same, plain
        # address-bar edit. A newer report can revoke it even during AX lag.
        raw = self.executor.s.state.get("ax_focus")
        latest = self._focus_element(raw) if isinstance(raw, dict) else None
        if latest == recorded:
            return None
        if latest and (not search_or_address_field(latest) or latest.get("dialog")):
            return [latest]
        return []

    @staticmethod
    def _focus_element(f):
        role, title, context = (_clean_text(f.get(k)) for k in ("role", "title", "context"))
        if not role:
            return None
        el = {"role": role[:64]}
        if title:
            el["title"] = title
        if context:
            el["dialog"] = context
        return el

    async def _start_cmd(self, cmd, frame):
        s = self.executor.s
        if s.mode == "drive" and isinstance(self.executor, WireSink):
            self.executor.before_gate(cmd)
        s.serial += 1
        s.cmd_id = f"c_{s.serial:012d}"
        # Where the line will act, so the overlay can fly there while the gate
        # decides (feedback only: nothing is posted before the gate allows it,
        # and a denied or stopped line never reaches the client).
        preview = target(cmd, frame) if (
            cmd.verb in MUTATING and cmd.verb != "copy" and s.mode != "guide" and self.browser is None
        ) else None
        if preview:
            await s.emit("computer.safety.started", cmd_id=s.cmd_id, target=preview, frame_seq=frame.seq)
        else:
            await s.emit("computer.safety.started", cmd_id=s.cmd_id)
        return preview

    async def _start_retry(self, cmd, frame) -> None:
        await self._start_cmd(cmd, frame)

    async def _dispatch(self, cmd, timing, frame, assessment=None, plan=None):
        if cmd.verb == "point" or self.refuses(cmd):
            # Not sent to the client: the pointer lane returns lines, and each
            # one comes back through this method (cmd id, gate, client ack).
            # Guide mode refuses acting lines before they get a command id.
            if cmd.verb == "point":
                self.executor.s.cmd_id = None  # a question point gets its own id
            return await Brain._dispatch(self, cmd, timing, frame, assessment, plan)
        s = self.executor.s
        if (self.interrupted.is_set() or self.killswitch.stopped) and not self._releasing:
            self._not_run(cmd)
            if assessment:
                assessment.cancel()
            return
        if self.refuses_draw(cmd, timing, assessment):
            return  # over a limit or not drawable on this client: no command id, the run goes on
        if self.skips_past_stroke_limit(cmd, timing, assessment):
            return  # past this turn's mouse-drawing limit: no command id, the run goes on next turn
        if self.refuses_long_type(cmd, timing, assessment):
            return  # too long for Windows Drive: no command id, the model splits it next turn
        if self.refuses_menu(cmd, timing, assessment):
            return  # this client has no `menu` capability: no command id, the run goes on
        if cmd.verb == "data" and self.refuses_data(cmd, timing, assessment):
            return  # did not check out: the model gets the reason, nothing was acted on
        if self.refuses_call(cmd, timing, assessment):
            return  # not a tool this brain offers: no command id, the run goes on
        if not s.local:
            sync_held(self.executor.held, s.state.get("held", []))
        preview = await self._start_cmd(cmd, frame)
        try:
            await super()._dispatch(cmd, timing, frame, assessment, plan)
        finally:
            if preview and s.sent_cmd_id != s.cmd_id:
                # It showed where it would act but never went out (blocked,
                # declined, stale target, repeat guard, stopped): the client
                # takes the overlay back instead of leaving it on that target.
                with suppress(Exception):
                    await s.emit("computer.safety.finished", cmd_id=s.cmd_id, withdrawn=True)
        timing.extra["cmd_id"] = s.cmd_id
        if timing.extra.get("verdict") == "deny" and getattr(self.gate, "expired_cmd", None) == s.cmd_id:
            timing.extra.setdefault("stop_reason", "Confirmation expired after 60 seconds. The command did not run.")
        error = timing.extra.get("error")
        if s.mode == "drive" and s.sent_cmd_id != s.cmd_id and isinstance(error, str) and error in DRIVE_STOP_REASONS:
            timing.extra.setdefault("stop_reason", DRIVE_STOP_REASONS[error])
        await self.report(timing)
        if timing.extra.get("repeat_skipped") and self._refused_line == cmd.as_written:
            # The app refused this same line last time: skipping it now and
            # taking the `done` after it would end the task as if it had run.
            self._done_summary = None
            self.killswitch.trigger("command failed or denied")
            return
        if timing.extra.get("repeat_skipped") or timing.extra.get("skipped"):
            # The repeat guard skipped it, or a stop landed while it was gated
            # and it was never sent: the stop or interrupt already in force
            # decides what happens next.
            return
        if timing.extra.get("clarification") in ("asked", "dry-run", "no", "cancel") or self._clarification_asked:
            return  # the action was held back behind a question; nothing ran
        if error and cmd.verb in draw.ALL_DRAW_VERBS:
            # A drawing the client could not show (over a password field, too
            # many on screen, drawing paused), or an inspect the client failed:
            # the model gets the feedback line, nothing was acted on, the run
            # goes on. Interrupting here dropped the turn's `done` (public #938).
            return
        # A failed copy must interrupt the turn before a later paste can
        # use the previous clipboard. Only the crop's freshness rule is shared.
        if error and cmd.verb == "inspect" and timing.extra.get("verdict") != "deny":
            # inspect posts no input, so a failure (a stale screen, or the client
            # finding no app at the point) is feedback. It must not interrupt the
            # turn and drop the lines after it (#938). A gate denial still does.
            if hint := recoverable(error, s.mode, s.platform):
                self.feedback.append(f"{cmd.raw} did not run ({error.split(':')[0]}): {hint}")
            return
        if error or timing.extra.get("verdict") == "deny":
            self._done_summary = None
            # A previous click may have succeeded. Its screen cannot verify the refused step.
            self._refused_turn = True
            self._refused_line = cmd.as_written
            if (
                self._turn_actions
                and self._turn_actions[-1] == cmd.as_written
                and self.gate.asked_cmd != s.cmd_id
                and posted_nothing(error, cmd, s)
            ):
                # Trying it again is no repeat. A line the user had to approve
                # still is: on a screen that stays the same they are not asked
                # a third time.
                self._turn_actions.pop()
                if self._turn_points:
                    self._turn_points.pop()
            self.interrupt("command rejected")
            if held_back(error, s, frame):
                pass  # the next turn waits for the pictures, at most frames_held_max_s
            elif error == "stale_target":
                await self._refresh_controls(frame, "stale_target", 5)
            elif (why := covered(error, cmd, s)) and self._recoveries < MAX_RECOVERIES:
                self._recoveries += 1
                self.feedback.append(why)
                self._refused_may_have_run = in_parts(cmd)
                seen = s.ring.newest()
                if in_parts(cmd) and not await s.ring.wait_for(lambda f: f.seq > seen.seq, 5):
                    self.killswitch.trigger("no fresh frame")
            elif (hint := recoverable(error, s.mode, s.platform)) and self._recoveries < MAX_RECOVERIES:
                # The client refused the line and posted nothing: tell the
                # planner why and let it try another way on the next turn.
                self._recoveries += 1
                code, _, detail = error.partition(":")
                detail = detail.strip()[:MAX_ERROR_DETAIL] if code in DETAIL_ERRORS else ""
                extra = f" App reported (untrusted): {detail}" if detail else ""
                if code == "uia":
                    self._refused_may_have_run = True
                    self.feedback.append(f"Unconfirmed {cmd.verb} (uia): {hint}")
                else:
                    self.feedback.append(f"{cmd.raw} did not run ({code}): {hint}{extra}")
                if code in ("uia", "bad_command") and "ax.elements" in s.capabilities:
                    await self._refresh_controls(frame, code, 1.0)
            else:
                self.killswitch.trigger(timing.extra.get("stop_reason") or "command failed or denied")
        elif cmd.verb == "note":
            await s.publish_tasks()
        elif cmd.verb in MUTATING:
            self._recoveries = 0
            self._refused_line = None
            if self.recording is not None and timing.extra.get("verdict") in ("allow", "confirm"):
                hit = None
                if cmd.verb in COORD_VERBS:
                    x, y = ("x1", "y1") if cmd.verb == "drag" else ("x", "y")
                    hit = self._hit(cmd.args[x], cmd.args[y])
                self.recording.acknowledge(cmd, hit)

    async def _refresh_controls(self, previous, code, timeout):
        """Re-observe before planning again. Never replay a rejected action here."""
        s = self.executor.s
        fresh = await s.ring.wait_for(lambda f: f.seq > previous.seq, timeout)
        if not fresh:
            self.killswitch.trigger("no fresh frame")
            return
        table = None
        if "ax.elements" in s.capabilities:
            table = await s.elements.wait_for(fresh.seq, fresh.width, fresh.height, timeout=0.3, wait_empty=True)
        suffix = "and element table" if table else "without a confirmed element table"
        self.feedback.append(f"{code}: the frame was refreshed {suffix}. Check the effect before acting.")

    def refuses_long_type(self, cmd, timing, assessment) -> bool:
        """A Windows Drive `type` line over WINDOWS_DRIVE_TYPE_CHARS is refused
        before it gets a command id or reaches the gate. The rest of the turn
        is skipped (a Return after it must not submit half a text) and the
        model is told to split the line; refused too often in a row, the task
        stops, as for a client refusal."""
        s = self.executor.s
        why = type_too_long(cmd, s.mode, s.platform)
        if why is None:
            return False
        self._not_run(cmd)
        if assessment is not None:
            assessment.cancel()
        timing.dispatched_t = self.clock.now()
        timing.extra["verdict"] = "deny"
        timing.extra["type_too_long"] = True
        self.confirmed.append(f"type ({len(cmd.args['text'])} characters) (refused: too long for Windows Drive)")
        self.print(f"  REFUSED type of {len(cmd.args['text'])} characters: over {WINDOWS_DRIVE_TYPE_CHARS}")
        self._log("type_too_long", chars=len(cmd.args["text"]))
        self._finish_timing(timing)
        self._done_summary = None
        self._refused_turn = True
        self.interrupt("command rejected")
        if self._recoveries < MAX_RECOVERIES:
            self._recoveries += 1
            self.feedback.append(why)
        else:
            self.killswitch.trigger("command failed or denied")
        return True

    async def report(self, timing):
        cmd_id = timing.extra.get("cmd_id")
        if cmd_id is None:
            # Refused in the brain before it got a command id (a system
            # shortcut in Background mode, guide mode, a drawing past its
            # limit): the client never ran it, so there is nothing to time.
            # Outside dry-run such a line still gets an app-response watcher,
            # and report_updates used to crash the task here (public #1226).
            return
        c = timing.clocks()
        await self.executor.s.emit(
            "clock.report",
            cmd_id=cmd_id,
            obs=c["observation"],
            net=c["transport"],
            inf=c["inference"],
            line=c["line"],
            disp=c["dispatch"],
            app=c["app_response"],
            fb=c["feedback"],
            confidence=timing.extra.get("confidence"),
        )
        timing.extra["reported"] = (timing.app_response_t, timing.feedback_t, timing.extra.get("confidence"))

    async def report_updates(self):
        """Re-send clocks that gained app response, feedback or confidence since."""
        for t in self.timings:
            if "cmd_id" not in t.extra:
                continue
            mark = (t.app_response_t, t.feedback_t, t.extra.get("confidence"))
            if (t.app_response_t is not None or t.extra.get("confidence") is not None) and t.extra.get(
                "reported"
            ) != mark:
                await self.report(t)
                t.extra["reported"] = mark

    # Drive: the app this task's key lines go to. The session's target app
    # when it has one; else the app in front when the task's first turn
    # started, then the app each open line brought up (opened_app). None: the
    # next fresh report names it (a link or a folder opened, no report yet).
    _key_app: str | None = None
    _key_anchored = False
    _keys_refused = False  # the last key line was refused here (_note_focus_moved)

    def fresh_front(self):
        """The front app the client reported after the last line that moved
        focus ran, else None. A report's `ax_focus.after_cmd` names the last
        line the client had run when it read the screen: at or past that
        line, the report is fresh (it can arrive just before that line's
        result). A report without one counts only when it arrived after that
        line's result. With a target app the client names only the target,
        and None means another app is in front."""
        s = self.executor.s
        name = s.state.get("frontmost_app")
        if not isinstance(name, str) or not _clean_text(name):
            return None
        focus = s.state.get("ax_focus")
        after = focus.get("after_cmd") if isinstance(focus, dict) else None
        if after is not None:
            serial = _cmd_serial(after)
            if serial < getattr(s, "focus_moved_serial", 0) or serial > s.serial:
                return None
        elif getattr(s, "state_t", 0.0) <= getattr(s, "focus_moved_t", 0.0):
            return None
        return name

    def _key_app_opened(self, result):
        if self.executor.s.mode != "drive":
            return
        if result.opened_app:
            self._key_app = result.opened_app
        elif result.opened_kind == "app":
            # A cold launch: the client names the opened app only once it is
            # in the running list, which lags just after a launch. Expect the
            # name asked for (a case-blind match); the first fresh report
            # that names it gives its real name.
            self._key_app = (_clean_text(result.command.args.get("text", "")) or "")[:80] or None
        else:
            self._key_app = None  # a link or a folder: the next fresh report names the app

    async def keys_elsewhere(self, cmd) -> bool:
        """Drive: a press, type or key hold goes to the app in front. True
        (refuse the line, as a stale target) unless a fresh client report names
        the app this task types into. A late report is waited for, up to
        FOCUS_REPORT_LAG_S, as a stale element press waits for its frame.
        Only clients that report the front app (the Mac app): Windows and
        Linux send no front app, and their lines run as before. A release
        always runs."""
        s = self.executor.s
        self._keys_refused = False  # asked for every line sent: only this line's refusal counts
        keys = cmd.verb in ("type", "press") or (cmd.verb == "hold" and cmd.args.get("key") != "mouse")
        if (
            not keys
            or s.mode != "drive"
            or getattr(s, "platform", None) in ("windows", "linux")
            or "frontmost_app" not in s.state
        ):
            return False
        expected = s.target_app or self._key_app
        t0 = time.monotonic()
        deadline = t0 + FOCUS_REPORT_LAG_S
        while True:
            front = self.fresh_front()
            if front is not None and (expected is None or front.casefold() == expected.casefold()):
                if not s.target_app:
                    self._key_app = front
                # App names and the verb only: never the line (typed text).
                self._log(
                    "keys_front",
                    verb=cmd.verb,
                    expected=expected,
                    front=front,
                    waited_s=round(time.monotonic() - t0, 3),
                )
                return False
            if time.monotonic() >= deadline or self._stopping():
                break
            await asyncio.sleep(0.05)
        name = s.state.get("frontmost_app")
        shown = (_clean_text(name) or "")[:80]  # the client's text, for the planner only
        self._log("keys_front", verb=cmd.verb, expected=expected, front=front, reported=shown, refused=True)
        self._keys_refused = True
        expected = (_clean_text(expected) or "")[:80]
        if expected and shown and shown.casefold() != expected.casefold():
            self.feedback.append(
                f"{cmd.raw} did not run: {shown} is in front, not {expected}, so its keys would have gone to "
                f'{shown}. Write open "{expected}" to go back first, or open "{shown}" if that is the app you need.'
            )
        else:
            self.feedback.append(
                f"{cmd.raw} did not run: the app in front is not known yet. Look at the screen, and open the "
                "app you mean before typing."
            )
        return True

    async def _turn(self, turn):
        if isinstance(self.executor, WireSink) and self.executor.s.mode == "drive":
            self.executor.begin_turn(turn)
            if not self._key_anchored:
                # Anchor keys before the first turn can change focus. Later
                # turns refresh the per-turn guard but only an acknowledged
                # open can change the task's keyboard destination.
                self._key_anchored = True
                self._key_app = self.fresh_front() or self.frontmost_app()
        result = await super()._turn(turn)
        await self.report_updates()
        return result

    async def run(self, task):
        try:
            result = await super().run(task)
            await self.report_updates()
            return result
        finally:
            if self.browser is not None:
                await self.browser.close()

    async def continue_run(self):
        try:
            return await super().continue_run()
        finally:
            if self.browser is not None:
                await self.browser.close()

    async def raw(self, lines, untasked=True, *, observed_table=None, observed_box=None):
        """Run command lines the caller wrote (MCP act, Live act, Insert,
        Instant) through the gate and the client. `untasked`: no task text
        stands behind them, so a pixel line on no known element asks when the
        offline check scores it (gate.assess); Instant passes False, the
        user's own spoken command at their pointer."""
        frame = self.ring.newest()
        if not frame or not lines:
            raise ValueError("need a frame and at least one command")
        if any(not isinstance(line, str) for line in lines):
            # A batch is text. Refuse a number or a null here, where the caller
            # can see which of its lines was not a string, instead of letting the
            # line parser fail with an AttributeError deep in the call.
            raise ValueError("invalid command batch: every line must be a string")
        if len(lines) > MAX_ACT_LINES:
            # Refused before any line is parsed or posted: running only the first
            # few and reporting on them would make the caller retry the batch and
            # repeat what already ran.
            raise ValueError(
                f"invalid command batch: {len(lines)} lines; one act call takes at most {MAX_ACT_LINES} and none ran"
            )
        # The table read for this frame, as a planner turn waits for it
        # (BrainLoop._turn): the client sends it just after the frame.
        table = await self.elements.wait_for(frame.seq, frame.width, frame.height) if self.elements else None
        # A local SkyUse action carries the very same immutable selection. Never
        # reinterpret the numbered row against a replacement accessibility tree.
        if observed_table is not None and (
            len(lines) != 1 or table is not observed_table or table.frame_seq < frame.seq
        ):
            raise ValueError("stale_target")
        commands = [parse_line(line, width=frame.width, height=frame.height, elements=table) for line in lines]
        if any(not isinstance(c, Command) or "\n" in line or "\r" in line for c, line in zip(commands, lines)):
            raise ValueError("invalid command batch")
        if observed_box is not None and (
            observed_table is None or observed_table.truncated or len(commands) != 1
            or commands[0].verb not in {"el_press", "el_type"}
            or type(observed_box) is not tuple or len(observed_box) != 4
            or not all(type(v) is int for v in observed_box) or min(observed_box[2:]) < 1
        ):
            raise ValueError("stale_target")
        self.task = "Direct commands"
        # The gate names what a pixel click lands on from this table (a
        # password field, a Pay button), as in a model turn.
        self.table, self._table_for = table, frame.seq
        # Keys an earlier act holds down turn these lines into chords, as in a turn.
        self._planned_held = set(self.gate.held)
        # No task text stands behind these lines (gate.assess, `untasked`);
        # cleared when the batch ends.
        self.gate.untasked = untasked
        with self.acting():
            try:
                for i, cmd in enumerate(commands, 1):
                    if self.elements:
                        # The gate names what a pixel click lands on from this
                        # table (`_plan`, then the name and dialog floors). A
                        # direct command has no task words for the offline
                        # decider to score, so without it a click on Send ran
                        # as an ordinary click (public #1573). Each line reads
                        # the table for the newest frame: an earlier line of
                        # the batch may have opened a dialog.
                        newest = self.ring.newest() or frame
                        self.table = await self.elements.wait_for(newest.seq, frame.width, frame.height)
                        self._table_for = newest.seq
                        if observed_table is not None and (
                            self.table is not observed_table or self.table.frame_seq < newest.seq
                        ):
                            raise ValueError("stale_target")
                    t = self.clock.now()
                    self._target_area = (observed_table, observed_box) if observed_box is not None else None
                    try:
                        await self._dispatch(cmd, ActionTiming(1, i, cmd.raw, frame.t, t, t, t, t), frame)
                    finally:
                        self._target_area = None
                    last = self.timings[-1].extra
                    # A withheld command may have a question but no verdict.
                    # Never advance a batch after a question or missing decision.
                    if last.get("clarification"):
                        if observed_table is not None:
                            raise ValueError("target_clarification")
                        break
                    if (self.interrupted.is_set() or not last.get("verdict")
                            or last["verdict"] == "deny" and not last.get("soft")):
                        break
            finally:
                # MCP act, Live act and Insert end here, and the caller then goes
                # back to Listening: never leave the mouse button down.
                await self._let_go_bounded("direct commands ended")
                self.gate.untasked = False
        return self.confirmed

    async def _release_after_stalled_move(self):
        """The move back stalled: send `release mouse` without waiting for
        its acknowledgement. The client runs lines in order, so the button
        goes up after the move, where it went down."""
        s = self.executor.s
        frame = self.ring.newest()
        if s.local or frame is None:
            return
        s.serial += 1
        s.cmd_id = f"c_{s.serial:012d}"
        item = dict(cmd_id=s.cmd_id, line="release mouse", seq=frame.seq, frame_seq=frame.seq, mode=s.mode)
        await s.emit("computer.commands", cmds=[item])
