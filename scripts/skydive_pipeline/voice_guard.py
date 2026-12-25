"""Exclusive local microphone use and an independent stop signal for hands-free listening."""
from __future__ import annotations

from contextlib import contextmanager
import os
import sys
import threading
import time

from . import session_access


class VoiceBusy(RuntimeError):
    pass


@contextmanager
def microphone_lease():
    """Never start a second listener or give it the first one's stop token."""
    if sys.platform == "win32":
        import ctypes as c
        from ctypes import wintypes as w
        k = c.WinDLL("kernel32", use_last_error=True)
        k.CreateEventW.argtypes = [c.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR]
        k.CreateEventW.restype = w.HANDLE
        k.CloseHandle.argtypes = [w.HANDLE]
        c.set_last_error(0)
        handle = k.CreateEventW(None, True, False, session_access.VOICE_EVENT)
        exists = c.get_last_error() == 183
        if not handle:
            raise VoiceBusy()
        try:
            if exists or session_access.event_exists(session_access.UPDATE_EVENT):
                raise VoiceBusy()
            yield
        finally:
            k.CloseHandle(handle)
    else:
        import fcntl
        import stat
        from .live_voice import settings_path
        from .studio_launcher import _exists
        path = settings_path().with_name("voice.lock")
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        _exists(path)
        fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os,"O_NOFOLLOW",0), 0o600)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
                raise VoiceBusy()
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise VoiceBusy() from None
            yield
        finally:
            os.close(fd)


def foreground():
    """Only on a spoken turn with explicit control access. Read no title or pixels."""
    if sys.platform != "win32":
        return None
    import ctypes as c
    from ctypes import wintypes as w
    u = c.WinDLL("user32")
    u.GetForegroundWindow.restype = w.HWND
    u.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    hwnd, pid = u.GetForegroundWindow(), w.DWORD()
    if hwnd and u.GetWindowThreadProcessId(hwnd, c.byref(pid)):
        return f"{hwnd}.{pid.value}"
    return None


def _desktop_check():
    import ctypes as c
    from ctypes import wintypes as w
    u = c.WinDLL("user32")
    u.GetAsyncKeyState.argtypes = [c.c_int]
    u.GetAsyncKeyState.restype = c.c_short
    u.OpenInputDesktop.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    u.OpenInputDesktop.restype = w.HANDLE
    u.CloseDesktop.argtypes = [w.HANDLE]
    u.GetUserObjectInformationW.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)]

    def check(display):
        # Escape is the only key inspected. Never hook or store ordinary keys.
        if u.GetAsyncKeyState(0x1B) & 0x8000:
            return "manual_stop"
        if display:
            handle = u.OpenInputDesktop(0,False,1)
            if not handle:
                return "desktop_unavailable"
            try:
                name, length = c.create_unicode_buffer(256), w.DWORD()
                if not u.GetUserObjectInformationW(handle, 2, name, c.sizeof(name), c.byref(length)):
                    return "desktop_unavailable"
                if name.value.casefold() != "default":
                    return "desktop_unavailable"
            finally:
                u.CloseDesktop(handle)
        return None
    return check


@contextmanager
def stop_guard(inbox, seconds):
    """Stop when the session is locked, the time expires, or Esc is pressed on Windows."""
    check = _desktop_check() if sys.platform == "win32" else None
    end = time.monotonic() + seconds if seconds else None
    if check and (reason := check(True)):
        inbox.stop(reason)
    done = threading.Event()

    def watch():
        after = 0.
        try:
            while not done.wait(.03 if check else .1):
                now = time.monotonic()
                if inbox.reason:
                    break
                if end and now >= end:
                    inbox.stop("time_limit")
                    break
                if check:
                    if reason := check(now >= after):
                        inbox.stop(reason)
                        break
                    if now >= after:
                        after = now + .4
        except Exception:
            inbox.stop("desktop_unavailable")

    worker = threading.Thread(target=watch, name="SkyUse speech stop", daemon=True)
    worker.start()
    try:
        yield
    finally:
        done.set()
        worker.join(1)
