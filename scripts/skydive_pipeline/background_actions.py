"""Checked background actions over one private app. Never send input twice."""
from __future__ import annotations

import asyncio
import math
from time import perf_counter
from dataclasses import dataclass

import risk

PRESS = frozenset({"button", "checkbox", "radio", "tab", "link", "menuitem", "row", "cell"})
EDIT = frozenset({"field", "combobox"})
# role() in the Windows reader and uia::role() in the private client.
UIA_ROLES = {"input": "field", "combo": "combobox", "split": "button",
             "item": "row", "tree": "row", "menu": "menuitem", "check": "checkbox"}


class Refused(ValueError):
    """Fixed diagnostic codes only. No UI text or user input in receipts."""


@dataclass(frozen=True)
class Request:
    label: str
    expect: str | None = None
    value: str | None = None
    role: str | None = None
    box: tuple[int, int, int, int] | None = None

    def __post_init__(self):
        for text in ((self.label,) if self.expect is None else (self.label, self.expect)):
            if (not isinstance(text, str) or not text.isprintable() or not 1 <= len(text) < 200
                    or text.strip() != text):
                raise Refused("invalid_label")
        if self.value is not None and (not isinstance(self.value, str) or not self.value.isprintable()
                                       or not 1 <= len(self.value) <= 1000):
            raise Refused("invalid_text")
        if self.role is not None:
            if not isinstance(self.role, str):
                raise Refused("invalid_role")
            role = UIA_ROLES.get(self.role, self.role)
            if role not in self.roles:
                raise Refused("invalid_role")
            object.__setattr__(self, "role", role)
        if self.box is not None:
            if (self.role is None or len(self.box) != 4
                    or any(type(n) is not int or not 0 <= n <= 1_000_000 for n in self.box)
                    or min(self.box[2:]) < 4):
                raise Refused("invalid_box")
        if risk.category(target=self.label, text=self.value or ""):
            raise Refused("confirmation_required")

    @property
    def roles(self):
        return EDIT if self.value is not None else PRESS


def named(table, label):
    from freefall.commands import element_name
    # Match the full accessible name, not a quoted, truncated prompt line.
    return [(number, item) for number, item in table.elements.items()
            if element_name(item) == label and item.get("source") != "text"]


def result_hits(table, label):
    # WPF exposes a button and its own TextBlock with the same caption.
    # Only collapse that pair. Separate statuses, buttons and ambiguous
    # layouts retain all their evidence.
    hits = named(table, label)
    if len(hits) == 2:
        buttons = [(n, v) for n, v in hits if v["role"] == "button"]
        captions = [v for _, v in hits if v["role"] == "text"]
        if len(buttons) == len(captions) == 1:
            outer, inner = buttons[0][1], captions[0]
            if (all(type(row.get(k)) is int for row in (inner, outer) for k in "xywh")
                    and min(inner["w"], inner["h"]) > 0
                    and all(outer[a] <= inner[a] and inner[a] + inner[s] <= outer[a] + outer[s]
                            for a, s in (("x", "w"), ("y", "h")))):
                return buttons
    return hits


def controls(table, request):
    # A Win32 EDIT and its STATIC caption often share an accessible name.
    # A caption is never a press/edit candidate. Preserve every real duplicate.
    return [(n, item) for n, item in named(table, request.label)
            if item["role"] not in {"text", "image"}
            and (request.role is None or item["role"] == request.role)]


def projected_box(box, bounds, frame, table):
    """Project a reader's physical UIA rectangle into a padded, possibly scaled frame."""
    crop = frame.meta.get("region") if frame is not None else None
    if (not bounds or not isinstance(crop, (tuple, list)) or len(crop) != 4
            or not all(type(v) in (int, float) and math.isfinite(v) for v in crop)
            or min(crop[2:]) < 1 or frame.seq != table.frame_seq
            or (frame.width, frame.height) != (table.width, table.height)):
        raise Refused("unbound_frame")
    x, y, w, h = box
    left, top, width, height = bounds
    if x + w > width or y + h > height:
        raise Refused("invalid_box")
    px, py = left + x - crop[0], top + y - crop[1]
    if min(px, py) < 0 or px + w > crop[2] or py + h > crop[3]:
        raise Refused("outside_capture")
    sx, sy = table.width / crop[2], table.height / crop[3]
    # The Rust UIA client rounds each component independently.
    return tuple(math.floor(n + .5) for n in (px * sx, py * sy, w * sx, h * sy))


def select(table, request, *, bounds=None, frame=None):
    from freefall.commands import element_names
    if table.truncated:
        raise Refused("incomplete_controls")
    matches = controls(table, request)
    if request.box is not None:
        rect = projected_box(request.box, bounds, frame, table)
        matches = [(n, item) for n, item in matches
                   if all(abs(item[k] - v) <= 1 for k, v in zip("xywh", rect))]
        if not matches:
            raise Refused("target_changed")
    if len(matches) != 1:
        raise Refused("ambiguous_target" if matches else "target_missing")
    number, item = matches[0]
    if item.get("enabled") is False:
        raise Refused("disabled_target")
    if item["role"] not in request.roles or (request.value is not None and item.get("can_type") is False):
        raise Refused("unsupported_control")
    if any(risk.category(target=name) for name in element_names(item)):
        raise Refused("confirmation_required")
    return number, item


def same_field(before, after):
    return all(before.get(k) == after.get(k) for k in ("role", "id", "x", "y", "w", "h"))


def line_for(number, request):
    from freefall.commands import quote
    if request.value is None:
        return f"press #{number}"
    return f"type #{number} " + quote(request.value)


async def next_frame(client, after, delay):
    ring = getattr(client.session, "ring", None)
    if ring is not None and hasattr(ring, "wait_for"):
        # Register directly on the running capture. Keep stop polling bounded
        # on static surfaces and never accept a duplicate frame as an effect.
        await ring.wait_for(lambda frame: frame.seq > after, .12)
    else:
        await asyncio.sleep(delay)


def boundary(client):
    frame = client.session.ring.newest()
    if frame is None:
        raise Refused("no_current_frame")
    captured = frame.meta.get("captured")
    if captured is None and getattr(client, "window_pin", None) is not None:
        raise Refused("unbound_frame")
    if captured is not None and (type(captured) not in (int, float) or not math.isfinite(captured)):
        raise Refused("unbound_frame")
    return frame.seq, captured


async def snapshot(client, check, *, after=0, captured_after=None):
    """Wait for UI Automation to catch up with the image, including a slow first tree."""
    delay = .04
    while True:
        check()
        evidence = await client.call("observe")
        check()
        if evidence is None:
            if not after:
                raise Refused("no_current_frame")
            await next_frame(client, after, delay)
            continue
        seq = evidence["seq"]
        if evidence.get("mode") != client.mode:
            raise Refused("mode_changed")
        table = client.session.elements.latest
        if (seq > after and evidence.get("controls_current") is True
                and table is not None and table.frame_seq == seq
                and any(i.get("source") != "text" for i in table.elements.values())):
            if captured_after is None:
                return seq, table
            latest, captured = boundary(client)
            if latest == seq and captured is not None and captured > captured_after:
                return seq, table
            if latest == seq and captured is not None:
                # The transport heartbeat can carry a cached WGC sample. Its
                # newer packet sequence is not evidence of a new presentation.
                after = seq
        if seq <= after:
            await next_frame(client, after, delay)
        else:
            await asyncio.sleep(delay)
            delay = min(.12, delay * 1.6)


async def perform(client, request, check, *, apply, result_timeout=5.0, bounds=None, timings=None,
                  context=None, after_ack=None):
    """A later frame alone is not a successful press or a successful edit."""
    started = perf_counter()
    base = dict(mode=client.mode, attempted=False, input_acknowledged=False,
                new_frame=False, effect_verified=False)
    try:
        async with asyncio.timeout(12):
            before_seq, before = await snapshot(client, check)
    except TimeoutError:
        raise Refused("controls_timeout") from None
    if context:
        context(before)
    frame = client.session.ring.newest() if request.box is not None else None
    number, item = select(before, request, bounds=bounds, frame=frame)
    base["role"] = item["role"]
    if timings is not None:
        timings["selection"] = round((perf_counter() - started) * 1000)
    if request.expect is not None:
        if named(before, request.expect):
            return dict(base, state="preexisting_result", expected_visible=True)
        base["expected_visible"] = False
    if not apply:
        return dict(base, state="ready")
    if client.mode != "background":
        raise Refused("mode_changed")
    check()
    if client.session.elements.latest is not before:
        raise Refused("target_changed")
    seq, stamp = before_seq, None
    if getattr(client, "window_pin", None) is not None:
        # Sample immediately before dispatch. Later packets can repeat the
        # cached picture with a newer sequence and freshly queried controls.
        seq, stamp = boundary(client)
        if seq != before_seq:
            raise Refused("target_changed")
    base.update(attempted=True, check_effect_before_retry=True)
    try:
        area = projected_box(request.box, bounds, frame, before) if request.box is not None else None
        sent = perf_counter()
        result = await client.call("act", lines=[line_for(number, request)], observed_table=before,
                                   observed_box=area)
        if not (len(result) == 1 and str(result[0]).endswith(" (ok)")):
            return dict(base, state="unconfirmed_input")
        base["input_acknowledged"] = True
        acknowledged = perf_counter()
        if timings is not None:
            timings["dispatch"] = round((acknowledged - sent) * 1000)
        if after_ack:
            seq, stamp = await after_ack()
        async with asyncio.timeout(result_timeout):
            while True:
                seq, current = await snapshot(client, check, after=seq, captured_after=stamp)
                if timings is not None and not base["new_frame"]:
                    timings["first_frame"] = round((perf_counter() - acknowledged) * 1000)
                base["new_frame"] = True
                if current.truncated:
                    continue
                if context:
                    context(current)
                found = controls(current, request)
                if request.box is not None:
                    found = [(n, row) for n, row in found if same_field(item, row)]
                base["target_changed"] = len(found) != 1 or item != found[0][1]
                if request.expect is not None:
                    hits = result_hits(current, request.expect)
                    if len(hits) > 1:
                        return dict(base, state="ambiguous_result")
                    if not hits:
                        continue
                    base["expected_visible"] = True
                    base.pop("check_effect_before_retry")
                    return dict(base, state="matched", effect_verified=True)
                if request.value is not None:
                    # Report only the equality, never a partial or existing field value.
                    if len(found) == 1 and same_field(item, found[0][1]):
                        expected = item.get("value", "") + request.value
                        # Values are normalized and capped in the transport.
                        if len(expected) < 200 and found[0][1].get("value") == expected:
                            base.pop("check_effect_before_retry")
                            return dict(base, state="value_matched", effect_verified=True)
                    continue
                return dict(base, state="needs_observation")
    except TimeoutError:
        return dict(base, state="effect_timeout")
    except Refused as exc:
        return dict(base, state="interrupted", reason=str(exc))
    except (ValueError, RuntimeError, OSError, AttributeError, TypeError):
        return dict(base, state="interrupted")
