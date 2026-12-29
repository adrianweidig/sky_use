"""Select one explicit file in a newly opened, verified common Open dialog."""
from __future__ import annotations

import asyncio
import contextlib
import ctypes as C
from ctypes import wintypes as W
from pathlib import Path, PureWindowsPath
import stat
from time import perf_counter

from .background_actions import Refused
from .owned_dialog import api, identity, kind, modal, process_id


def require(ok, code="unverified_dialog"):
    if not ok:
        raise Refused(code)


def validate_path(text):
    require(isinstance(text, str) and text.isprintable() and 4 < len(text) < 260, "invalid_path")
    path = PureWindowsPath(text)
    require(path.is_absolute() and len(path.drive) == 2 and path.drive[0].isascii()
            and path.drive[0].isalpha() and str(path) == text and not set(text[2:]) & set(':*?"<>|')
            and all(part not in {".", ".."} and part.rstrip(". ") == part for part in path.parts[1:])
            and path.suffix.casefold() not in {".lnk", ".url", ".website", ".search-ms", ".library-ms",
                                               ".exe", ".cmd", ".bat", ".ps1", ".msi", ".scr", ".com"},
            "invalid_path")
    require(len(path.name) < 200, "invalid_filename")
    return path


@contextlib.contextmanager
def local_file(text):
    path = Path(validate_path(text))
    k = api()[1]
    k.GetDriveTypeW.argtypes = [W.LPCWSTR]
    require(k.GetDriveTypeW(path.anchor) == 3, "local_file_required")
    k.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE]
    k.CreateFileW.restype = W.HANDLE
    k.GetFinalPathNameByHandleW.argtypes = [W.HANDLE, W.LPWSTR, W.DWORD, W.DWORD]
    k.GetFileType.argtypes = [W.HANDLE]
    for part in [*reversed(path.parents), path]:
        require(not part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, "linked_file")
    require(path.is_file(), "local_file_required")
    # Open an existing file for read only. Prevent replacement during selection.
    h = k.CreateFileW(text, 0x80000000, 1, None, 3, 0x00200000, None)
    require(h and h != W.HANDLE(-1).value, "file_unavailable")
    try:
        actual = C.create_unicode_buffer(32768)
        require(k.GetFileType(h) == 1 and k.GetFinalPathNameByHandleW(h, actual, len(actual), 0)
                and actual.value == "\\\\?\\" + text, "file_changed")
        yield path.name
    finally:
        k.CloseHandle(h)


def checked_message(hwnd, msg, wp=0, lp=None):
    u = api()[0]
    u.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT,
                                      C.POINTER(C.c_size_t)]
    u.SendMessageTimeoutW.restype = C.c_ssize_t
    result = C.c_size_t()
    # Abort on hang or target destruction. Never retry a timed-out mutation.
    address = 0 if lp is None else C.cast(lp, C.c_void_p).value
    require(u.SendMessageTimeoutW(hwnd, msg, wp, address, 0x23, 450, C.byref(result)), "dialog_timeout")
    return result.value


def read(hwnd, limit=320):
    buf = C.create_unicode_buffer(limit + 1)
    require(checked_message(hwnd, 0x000D, len(buf), buf) < limit)
    return buf.value


def controls(dialog, pid, title, caption):
    u = api()[0]
    u.GetDlgCtrlID.argtypes = [W.HWND]
    u.GetParent.argtypes = [W.HWND]
    u.GetParent.restype = W.HWND
    style = u.GetWindowLongW
    style.argtypes = [W.HWND, C.c_int]
    require(read(dialog) == title, "dialog_title_changed")
    children = []

    @C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def visit(child, _):
        children.append(child)
        return len(children) < 1024

    u.EnumChildWindows.argtypes = [W.HWND, type(visit), W.LPARAM]
    u.EnumChildWindows(dialog, visit, 0)
    require(len(children) < 1024)
    fields, buttons = [], []
    for child in children:
        if not u.IsWindowVisible(child) or not u.IsWindowEnabled(child) or process_id(child) != pid:
            continue
        key = u.GetDlgCtrlID(child)
        cls = kind(child).casefold()
        if (cls == "button" and key == 1 and u.GetParent(child) == dialog
                and style(child, -16) & 0xF in {0, 1, 0xc, 0xd}):
            buttons.append(child)
        if cls != "edit":
            continue
        parent = u.GetParent(child)
        # Standard edt1 or the edit embedded in the common filename combo (cmb13).
        file_edit = key == 0x480 and parent == dialog
        for _ in range(4):
            if not parent or parent == dialog:
                break
            if (kind(parent).casefold() in {"combobox", "comboboxex32"}
                    and u.GetDlgCtrlID(parent) == 0x47c and process_id(parent) == pid):
                file_edit = True
                break
            parent = u.GetParent(parent)
        if file_edit and style(child, -16) and not style(child, -16) & (0x20 | 0x800 | 0x4):
            fields.append(child)
    require(len(fields) == len(buttons) == 1, "dialog_controls_changed")
    require(read(buttons[0]).replace("&", "") == caption, "open_button_changed")
    return fields[0], buttons[0]


async def choose(window, step, check, timeout, receipt, before_open):
    from freefall.safety.acting import acting
    deadline = perf_counter() + timeout
    while True:
        check()
        info = modal(window)
        if info and info["state"] == "owned_dialog":
            break
        require(perf_counter() < deadline, "dialog_timeout")
        await asyncio.sleep(.035)
    dialog, pid = map(int, info["window"].split("."))
    require(getattr(check, "dialog", None) in (None, info["window"]), "dialog_changed")
    check.dialog = info["window"]
    stamp = identity(pid)
    require(stamp)
    import engine
    require(engine.native("access_check", hwnd=dialog, pid=pid).get("allowed") is True, "access_denied")
    # A common dialog may become visible before its child controls are enabled.
    while True:
        check()
        require(modal(window) == info and identity(pid) == stamp, "dialog_changed")
        try:
            field, button = controls(dialog, pid, step["title"], step["open"])
            break
        except Refused as exc:
            if str(exc) != "dialog_controls_changed" or perf_counter() >= deadline:
                raise
            await asyncio.sleep(.035)

    def verify():
        check()
        require(perf_counter() < deadline and modal(window) == info and identity(pid) == stamp
                and (field, button) == controls(dialog, pid, step["title"], step["open"]), "dialog_changed")
        check()

    receipt["cross_process"] = info["cross_process"]
    with acting():
        verify()
        require(read(field) == "", "filename_not_empty")
        check()
        value = C.create_unicode_buffer(step["path"])
        require(checked_message(field, 0x000C, 0, value) == 1, "filename_uncertain")
        verify()
        require(read(field) == step["path"], "filename_mismatch")
        receipt["filename_verified"] = True
        check()
        # Notify only the identified IDOK child of the exact bound Open dialog.
        # BM_CLICK can focus the button or fail on an inactive dialog.
        boundary = before_open()
        check()
        checked_message(dialog, 0x0111, 1, W.HWND(button))
    while True:
        check()
        if process_id(dialog) != pid and modal(window) is None:
            receipt["dialog_closed"] = True
            return boundary
        require(perf_counter() < deadline, "dialog_did_not_close")
        await asyncio.sleep(.035)
