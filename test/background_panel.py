"""Non-activating Windows fixture for the private, background-only input path.

Pass an empty scratch directory. The owner touches 'stop' to exit. There is
also a timeout. No app content, keyboard, clipboard or cursor is recorded.
"""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import sys
import time

U = C.WinDLL("user32", use_last_error=True)
U.SetThreadDpiAwarenessContext(C.c_void_p(-4))
U.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int,
                               C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p]
U.CreateWindowExW.restype = U.GetForegroundWindow.restype = W.HWND
U.SetWindowPos.argtypes = [W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT]
U.SetWindowTextW.argtypes = [W.HWND, W.LPCWSTR]
U.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
U.DestroyWindow.argtypes = [W.HWND]
U.PeekMessageW.argtypes = [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT]
U.DispatchMessageW.argtypes = [C.POINTER(W.MSG)]
U.EnableWindow.argtypes = [W.HWND, W.BOOL]
U.CallWindowProcW.argtypes = [C.c_void_p, W.HWND, W.UINT, W.WPARAM, W.LPARAM]
U.CallWindowProcW.restype = C.c_ssize_t
U.SetWindowLongPtrW.argtypes = [W.HWND, C.c_int, C.c_void_p]
U.SetWindowLongPtrW.restype = C.c_void_p
WNDPROC = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)


def main(folder):
    # Always at the bottom of the Z order. No focus, simulated input or
    # access to the contents of any other window.
    def make(kind, text, x, y, w, h, parent=None, index=0, flags=0):
        style = 0x50000000 | flags if parent else 0x82c00000
        hwnd = U.CreateWindowExW(0 if parent else 0x08000000, kind, text, style,
                                 x, y, w, h, parent, index, None, None)
        if not hwnd:
            raise C.WinError(C.get_last_error())
        return hwnd

    folder.mkdir(exist_ok=True)
    tag = "SkyUse background lab " + str(os.getpid())
    win = make("STATIC", tag, 80, 120, 580, 322)
    counts = dict(presses=0, changes=0, other=0, chosen=0, activated=False, foreground=False,
                  activation_message=False, typed=False, ready=False)
    due = None

    @WNDPROC
    def handler(hwnd, message, wp, lp):
        nonlocal due
        if message == 6 and wp & 0xffff:
            counts["activated"] = counts["activation_message"] = True
            if U.GetForegroundWindow() == hwnd:
                counts["foreground"] = True
        if message == 0x111:
            key, event = wp & 0xffff, wp >> 16
            if key == 101 and event == 0:
                counts["presses"] += 1
                U.SetWindowTextW(status, "Working")
                due = time.monotonic() + 1.65
            elif key == 102 and event == 0x0300:
                counts["changes"] += 1
                content = C.create_unicode_buffer(60)
                U.GetWindowTextW(edit, content, len(content))
                counts["typed"] = content.value == "Café 17"
                if counts["typed"]:
                    U.SetWindowTextW(status, "Entry accepted")
            elif event == 0 and key == 105:
                counts["chosen"] += 1
                U.SetWindowTextW(status, "Second option")
            elif event == 0 and key in (103, 104, 106):
                counts["other"] += 1
            return 0
        return U.CallWindowProcW(old, hwnd, message, wp, lp)

    try:
        make("BUTTON", "Prepare report", 24, 21, 208, 46, win, 101)
        status = make("BUTTON", "Waiting", 262, 21, 258, 46, win, 103)
        make("STATIC", "Project name", 24, 91, 158, 30, win, 111)
        edit = make("EDIT", "", 200, 86, 320, 38, win, 102, 0x00810080)
        make("BUTTON", "Same label", 24, 146, 210, 44, win, 104)
        make("BUTTON", "Same label", 262, 146, 258, 44, win, 105)
        disabled = make("BUTTON", "Unavailable", 24, 210, 210, 42, win, 106)
        U.EnableWindow(disabled, False)
        make("STATIC", "Local checks", 266, 218, 210, 34, win, 112)
        old = U.SetWindowLongPtrW(win, -4, C.cast(handler, C.c_void_p))
        if not old or not U.SetWindowPos(win, 1, 80, 120, 580, 322, 0x0050):
            raise C.WinError(C.get_last_error())
        msg = W.MSG()
        last = None
        deadline = time.monotonic() + 360
        while time.monotonic() < deadline and not (folder / "stop").exists():
            U.MsgWaitForMultipleObjectsEx(0, None, 18, 0x04FF, 0x0004)
            while U.PeekMessageW(C.byref(msg), None, 0, 0, 1):
                U.TranslateMessage(C.byref(msg))
                U.DispatchMessageW(C.byref(msg))
            if due and time.monotonic() >= due:
                U.SetWindowTextW(status, "Report ready")
                counts["ready"] = True
                due = None
            if U.GetForegroundWindow() == win:
                counts["activated"] = counts["foreground"] = True
            if last != counts:
                (folder / "result.part").write_text(json.dumps(dict(window=f"{win}.{os.getpid()}", **counts)))
                (folder / "result.part").replace(folder / "result.json")
                last = counts.copy()
            if counts["activated"]:
                break
    finally:
        U.DestroyWindow(win)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
