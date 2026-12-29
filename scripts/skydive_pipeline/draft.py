"""Windows draft transactions. Never use keys, clipboard, append or automatic retry."""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
import unicodedata


def normalize(value):
    if not isinstance(value, str):
        raise ValueError("invalid_draft")
    value = value.replace("\r\n", "\n")
    if (not value.strip() or any(c not in "\n\t" and
            (unicodedata.category(c) in {"Cc", "Cs", "Zl", "Zp"} or
             c in "\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069") for c in value)
            or len(value.encode("utf-16-le")) > 16384):
        raise ValueError("invalid_draft")
    return value


def validate(label, box, text):
    if (not isinstance(label, str) or not 1 <= len(label) < 200 or not label.isprintable()
            or label != label.strip() or type(box) not in (list, tuple) or len(box) != 4
            or any(type(n) is not int or not 0 <= n <= 32768 for n in box)
            or min(box[2:]) < 4):
        raise ValueError("invalid_draft_target")
    return normalize(text)


class DraftError(ValueError):
    def __init__(self, code, attempted=False):
        super().__init__(code)
        self.attempted = attempted
        self.details = dict(code=code, attempted=attempted, check_effect_before_retry=attempted,
                            effect_verified=False)


_CODES = ("ok", "invalid_draft", "target_changed", "target_missing", "ambiguous_target",
          "protected_target", "unsupported_draft", "draft_not_empty", "stopped",
          "draft_uncertain", "draft_mismatch", "draft_interrupted")


def transact(dll, window, bounds, label, box, text, check, *, mode, focused, multiline=False, provider=None):
    value = validate(label, box, text)
    hwnd, pid = map(int, window.split("."))
    left, top, width, height = bounds
    x, y, w, h = box
    if x + w > width or y + h > height:
        raise DraftError("target_changed")
    rect = W.RECT(left+x, top+y, left+x+w, top+y+h)
    callback = C.WINFUNCTYPE(C.c_int)
    failures = []

    @callback
    def allowed():
        if failures:
            return 0
        try:
            check()
            return 1
        except BaseException as exc:
            failures.append(exc)
            return 0

    try:
        operation = dll.sky_hosted_draft if provider else dll.sky_draft
    except AttributeError:
        raise DraftError("unsupported_draft") from None
    operation.argtypes = [W.HWND, W.DWORD, C.POINTER(W.RECT), W.LPCWSTR, W.LPCWSTR,
                          C.c_int, C.c_int, callback] + ([W.LPCWSTR] if provider else [])
    operation.restype = C.c_int
    check()
    status = operation(hwnd, pid, C.byref(rect), label, value,
                       {"preview": 0, "write": 1, "verify": 2}[mode], 1 if focused else 2 if multiline else 0, allowed,
                       *([provider] if provider else []))
    if failures and status not in (9, 10, 11):
        raise failures[0]
    if status:
        code = _CODES[status] if 0 < status < len(_CODES) else "draft_uncertain"
        raise DraftError(code, attempted=mode == "write" and (status >= 9 or status < 0))
    return dict(characters=len(value), lines=value.count("\n")+1, effect_verified=mode != "preview")
