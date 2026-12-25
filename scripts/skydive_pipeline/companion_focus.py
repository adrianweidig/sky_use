"""Verify an editable control in the authorized crop, without reading its contents."""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from functools import lru_cache


@dataclass(frozen=True)
class Field:
    identity: object
    box: tuple[int, int, int, int]
    role: str = "AXTextField"


def _portable(desktop, window, generation, bounds):
    target, io = desktop.window, desktop.io
    if (target.token != window or desktop.generation != generation or io.read_only
            or tuple(target.bounds) != bounds or io.foreground() != target.xid):
        return None
    if sys.platform == "linux":
        kind, identity, box = io.access(target, focus="edit_bounds")
        if kind != "edit" or identity is None or box is None:
            return None
        field = Field(identity, tuple(box))
    elif sys.platform == "darwin":
        from desktop_macos import AX, attribute, box
        kind, item = io.access(target, focus=True)
        if kind != "edit" or item is None:
            return None
        role = attribute(item, "AXRole")
        if role not in ("AXTextField", "AXTextArea", "AXSearchField"):
            return None
        # Check writability without requesting AXValue itself.
        status, writable = AX.AXUIElementIsAttributeSettable(item, "AXValue", None)
        if status != AX.kAXErrorSuccess or not writable or not attribute(item, "AXEnabled"):
            return None
        x, y, w, h = box(item)
        field = Field(item, (x - bounds[0], y - bounds[1], w, h), role)
    else:
        return None
    return field if io.foreground() == target.xid and io.current(target) == target else None


@lru_cache(maxsize=1)
def _user32():
    import ctypes as c
    from ctypes import wintypes as w

    class ThreadInfo(c.Structure):
        _fields_ = ([("size", w.DWORD), ("flags", w.DWORD)]
                    + [(name, w.HWND) for name in ("active", "focus", "capture", "menu", "move", "caret")]
                    + [("caret_rect", w.RECT)])

    u = c.WinDLL("user32")
    for name, result, *args in (
        ("GetForegroundWindow", w.HWND),
        ("GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD)),
        ("GetGUIThreadInfo", w.BOOL, w.DWORD, c.POINTER(ThreadInfo)),
        ("GetAncestor", w.HWND, w.HWND, w.UINT),
        ("GetClassNameW", c.c_int, w.HWND, w.LPWSTR, c.c_int),
        ("GetWindowLongW", w.LONG, w.HWND, c.c_int),
        ("GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT)),
        ("IsWindowEnabled", w.BOOL, w.HWND),
        ("IsWindowVisible", w.BOOL, w.HWND),
    ):
        fn = getattr(u, name)
        fn.argtypes, fn.restype = args, result
    return u, ThreadInfo


def _windows(window, bounds):
    import ctypes as c
    from ctypes import wintypes as w
    u, info_type = _user32()
    owner, pid = map(int, window.split("."))
    actual, info = w.DWORD(), info_type()
    info.size = c.sizeof(info)
    tid = u.GetWindowThreadProcessId(owner, c.byref(actual))
    if (not tid or actual.value != pid or u.GetForegroundWindow() != owner
            or not u.GetGUIThreadInfo(tid, c.byref(info)) or not info.focus):
        return None
    child = info.focus
    if (u.GetAncestor(child, 2) != owner or not u.GetWindowThreadProcessId(child, c.byref(actual))
            or actual.value != pid or not u.IsWindowEnabled(child) or not u.IsWindowVisible(child)):
        return None
    name = c.create_unicode_buffer(128)
    style = u.GetWindowLongW(child, -16)  # GWL_STYLE
    # Web views and custom controls need independent evidence. A container
    # HWND never identifies the focused field in a page.
    if (not style or style & (0x20 | 0x800)  # ES_PASSWORD or ES_READONLY
            or not u.GetClassNameW(child, name, len(name))
            or not re.fullmatch(r"edit|richedit(?:20[aw]|50[aw]|d2d(?:pt)?)?", name.value, re.IGNORECASE)):
        return None
    r = w.RECT()
    if (not u.GetWindowRect(child, c.byref(r)) or u.GetForegroundWindow() != owner
            or not u.GetGUIThreadInfo(tid, c.byref(info)) or info.focus != child):
        return None
    return Field((pid, child), (r.left - bounds[0], r.top - bounds[1], r.right - r.left, r.bottom - r.top))


def read(desktop, identity, region):
    """Return a local identity only for a focused field wholly inside the crop."""
    try:
        window, generation, bounds = identity
        if sys.platform == "win32":
            field = _windows(window, bounds)
        else:
            field = _portable(desktop, window, generation, bounds)
        if field is None or any(type(i) is not int for i in field.box):
            return None
        x, y, w, h = field.box
        left, top, width, height = region
        if left <= x and top <= y and 0 < w <= left + width - x and 0 < h <= top + height - y:
            return field
    except Exception:  # noqa: BLE001 -- platform-specific AX, COM and AT-SPI errors all mean no proof
        # Unsupported controls, stale references and unavailable permission
        # leave the existing confirmation gate intact.
        return None
    return None
