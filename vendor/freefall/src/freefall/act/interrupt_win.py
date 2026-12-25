"""Windows low-level input hooks: WH_KEYBOARD_LL + WH_MOUSE_LL (ctypes).

Listen-only: the hooks always call CallNextHookEx and never modify or block
events. Our own injected events carry OUR_TAG in dwExtraInfo and are ignored
by the shared UserInputMonitor.handle logic.
"""

from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes

from .._win32 import OUR_TAG
from .confirm_win import KEYS, KeyFilter

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

WM_QUIT = 0x0012

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_MBUTTONDOWN = 0x0207
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_MOUSEHWHEEL = 0x020E

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t

MOUSE_KINDS = {
    WM_MOUSEMOVE: "mouse_move",
    WM_LBUTTONDOWN: "mouse_down",
    WM_RBUTTONDOWN: "mouse_down",
    WM_MBUTTONDOWN: "mouse_down",
    WM_XBUTTONDOWN: "mouse_down",
    WM_MOUSEWHEEL: "scroll",
    WM_MOUSEHWHEEL: "scroll",
}


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


if not hasattr(ctypes, "WINFUNCTYPE"):
    raise ImportError("Windows input hooks require Win32 callbacks")
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)


def key_event(wparam: int, info: KBDLLHOOKSTRUCT) -> tuple[str, int, bool] | None:
    """(kind, virtual-key code, tagged) for key-down events, else None."""
    if wparam not in (WM_KEYDOWN, WM_SYSKEYDOWN):
        return None
    return "key_down", int(info.vkCode), int(info.dwExtraInfo) == OUR_TAG


def mouse_event(wparam: int, info: MSLLHOOKSTRUCT) -> tuple[str, bool] | None:
    """(kind, tagged) for the mouse messages the tap cares about, else None."""
    kind = MOUSE_KINDS.get(wparam)
    if kind is None:
        return None
    return kind, int(info.dwExtraInfo) == OUR_TAG


def _api() -> tuple[ctypes.CDLL, ctypes.CDLL]:
    if sys.platform != "win32":
        raise OSError("Installing input hooks requires Windows")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HANDLE
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
        wintypes.UINT,
    ]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.PostThreadMessageW.restype = wintypes.BOOL
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HANDLE
    return user32, kernel32


def _last_error() -> int:
    if not hasattr(ctypes, "get_last_error"):
        raise OSError("Win32 error details are unavailable")
    return ctypes.get_last_error()


def run_hook(monitor) -> None:
    """Install both hooks on the calling thread and pump messages until stopped."""
    user32, kernel32 = _api()
    approvals = None
    if getattr(monitor, "confirm_keys", False):
        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = ctypes.c_short
        kernel32.GetTickCount64.restype = ctypes.c_ulonglong
        approvals = KeyFilter(user32.GetAsyncKeyState)
    msg = wintypes.MSG()
    # Create this thread's message queue before another thread can post WM_QUIT.
    user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

    def keyboard_proc(n_code, wparam, lparam):
        if n_code >= 0:
            try:
                event = KBDLLHOOKSTRUCT.from_address(int(lparam))
                parsed = key_event(int(wparam), event)
                if approvals is not None and event.vkCode in KEYS and event.dwExtraInfo != OUR_TAG:
                    # Preserve a takeover for an injected, modified or auto-repeat
                    # key. Only the original physical down can answer a prompt.
                    up = wparam in (WM_KEYUP, WM_SYSKEYUP)
                    fresh = approvals.fresh(event.vkCode, event.flags, up=up)
                    if parsed:
                        age_ms = (kernel32.GetTickCount64() - event.time) & 0xFFFFFFFF
                        key = event.vkCode if fresh and wparam == WM_KEYDOWN else None
                        monitor.handle("key_down", key, False, time.monotonic() - age_ms / 1000)
                elif parsed:
                    monitor.handle(*parsed)
            except Exception:
                pass
        return user32.CallNextHookEx(None, n_code, wparam, lparam)

    def mouse_proc(n_code, wparam, lparam):
        if n_code >= 0:
            try:
                parsed = mouse_event(int(wparam), MSLLHOOKSTRUCT.from_address(int(lparam)))
                if parsed:
                    kind, tagged = parsed
                    monitor.handle(kind, None, tagged)
            except Exception:
                pass
        return user32.CallNextHookEx(None, n_code, wparam, lparam)

    kb_proc = HOOKPROC(keyboard_proc)
    mouse_proc_ref = HOOKPROC(mouse_proc)
    hmod = kernel32.GetModuleHandleW(None)
    h_keyboard = user32.SetWindowsHookExW(WH_KEYBOARD_LL, kb_proc, hmod, 0)
    if not h_keyboard:
        monitor.error = f"could not install keyboard hook (Windows error {_last_error()})"
        monitor._ready.set()
        return
    h_mouse = user32.SetWindowsHookExW(WH_MOUSE_LL, mouse_proc_ref, hmod, 0)
    if not h_mouse:
        err = _last_error()
        user32.UnhookWindowsHookEx(h_keyboard)
        monitor.error = f"could not install mouse hook (Windows error {err})"
        monitor._ready.set()
        return
    # Both callback objects stay in this stack frame until we unhook.
    monitor._hook_thread_id = int(kernel32.GetCurrentThreadId())
    monitor._ready.set()
    try:
        while not monitor.error:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret == -1:
                if sys.platform != "win32":
                    raise OSError("GetMessageW failed")
                raise ctypes.WinError(ctypes.get_last_error())
            if ret == 0:
                break
    finally:
        user32.UnhookWindowsHookEx(h_keyboard)
        user32.UnhookWindowsHookEx(h_mouse)
        monitor._hook_thread_id = None


def stop_hook(monitor) -> None:
    thread_id = getattr(monitor, "_hook_thread_id", None)
    if not thread_id:
        return
    user32, _kernel32 = _api()
    user32.PostThreadMessageW(int(thread_id), WM_QUIT, 0, 0)
    thread = getattr(monitor, "_thread", None)
    if thread is not None and thread.is_alive() and thread is not threading.current_thread():
        thread.join(timeout=2.0)
    monitor._hook_thread_id = None
