"""Project one normalized pointer update into a checked, offline SkyUse preview.

The input profile is local. No binary loading, network, session or input dispatch.
See docs/skydive-interop.md for the evidence and required caller assertions.
"""
from dataclasses import dataclass
import re

from .anchors import Anchors

_HEADER = {"op", "command_id", "input_video_capture_ntp_ms"}
_POINT = {"x", "y"}


@dataclass(frozen=True)
class Review:
    """Window-relative positions only. No reusable preview token or executable plan."""

    action: str
    point: tuple[int, int]
    end: tuple[int, int] | None = None
    ticks: int | None = None


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _completed(updates, capture_ms):
    """One already assembled command. Partial updates never supply action data."""
    _require(type(updates) in (list, tuple) and 1 <= len(updates) <= 64, "invalid_sequence")
    _require(type(capture_ms) is int and 0 < capture_ms < 2**63, "invalid_capture")
    for index, item in enumerate(updates):
        _require(type(item) is dict, "invalid_update")
        op = item.get("op")
        _require(type(op) is str and op != "cancelled", "cancelled_or_missing")
        last = index == len(updates) - 1
        expected = "ready" if last else ("begin" if index == 0 else "delta")
        _require(op == expected, "incomplete_or_reordered")
        _require(item.keys() == (_HEADER | {"command"} if last else _HEADER), "invalid_update")
        uid = item["command_id"]
        _require(type(uid) is str and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", uid)
                 and uid == updates[0]["command_id"], "invalid_command_id")
        stamp = item["input_video_capture_ntp_ms"]
        _require(type(stamp) is int and stamp == capture_ms, "stale_capture")
    return updates[-1]["command"]


def _point(obj, size):
    _require(type(obj) is dict and obj.keys() == _POINT, "invalid_point")
    xy = [obj["x"], obj["y"]]
    _require(all(type(v) is int and 0 <= v < limit for v, limit in zip(xy, size)),
             "outside_preview")
    return xy


def _step(command, size, units_per_up):
    _require(type(command) is dict, "invalid_command")
    kind = command.get("type")
    _require(type(kind) is str and kind in ("move", "click", "drag", "scroll"),
             "unsupported_command")
    if kind == "drag":
        _require(command.keys() == {"type", "from", "to"}, "invalid_drag")
        start = _point(command["from"], size)
        end = _point(command["to"], size)
        _require(start != end, "empty_drag")
        return dict(action="drag", point=start, to=end)

    extras = {"move": set(), "click": {"button"}, "scroll": {"dx", "dy"}}
    _require(command.keys() == {"type", "x", "y"} | extras[kind], "unexpected_fields")
    point = _point({k: command[k] for k in _POINT}, size)
    if kind == "click":
        button = command["button"]
        _require(type(button) is str and button in ("left", "right"), "unsupported_button")
        kind = "click" if button == "left" else "right"
    if kind == "scroll":
        dx, dy = command["dx"], command["dy"]
        _require(type(dx) is int and dx == 0 and type(dy) is int, "unsupported_scroll")
        _require(type(units_per_up) is int and 0 < abs(units_per_up) <= 2**31
                 and 0 < abs(dy) <= 12 * abs(units_per_up)
                 and dy % units_per_up == 0, "uncalibrated_scroll")
        return dict(action="wheel", point=point, ticks=dy // units_per_up)
    return dict(action=kind, point=point)


def review_pointer(updates, *, anchors: Anchors, anchor, state, current_jpeg, capture_ms,
                   coordinates, safety_outcome, units_per_up=None) -> Review:
    """Review one command referring to the exact original preview, without acting.

    The caller supplies independent capture metadata, not values copied from the
    command. 'preview_pixels' means the same crop, orientation, dimensions and
    pixel origin. units_per_up is the signed source delta for one upward notch.
    """
    _require(type(safety_outcome) is str and safety_outcome == "allowed", "not_allowed")
    _require(type(coordinates) is str and coordinates == "preview_pixels", "ambiguous_space")
    command = _completed(updates, capture_ms)
    preview = anchors.last_preview
    _require(preview is not None, "missing_preview")
    step = _step(command, preview.size, units_per_up)
    step.update(via="preview", anchor=anchor, target="Pointer preview")
    _require(anchors.reference(state, step) is preview, "replaced_preview")
    point, end = preview.verify(current_jpeg, step)
    _require(anchors.last_preview is preview, "replaced_preview")
    return Review(step["action"], point, end, step.get("ticks"))
