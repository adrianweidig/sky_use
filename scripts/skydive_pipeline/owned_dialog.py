"""Read the owner relationship without activating, naming or dismissing a dialog."""
import ctypes as C
from ctypes import wintypes as W
from functools import lru_cache


@lru_cache(maxsize=1)
def api():
    u = C.WinDLL("user32", use_last_error=True)
    k = C.WinDLL("kernel32", use_last_error=True)
    d = C.WinDLL("dwmapi", use_last_error=True)
    u.GetWindow.argtypes = [W.HWND, W.UINT]
    u.GetWindow.restype = W.HWND
    u.GetForegroundWindow.restype = W.HWND
    u.IsWindowEnabled.argtypes = u.IsWindowVisible.argtypes = u.IsIconic.argtypes = [W.HWND]
    u.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
    u.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
    k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k.OpenProcess.restype = W.HANDLE
    k.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)]
    k.GetProcessTimes.argtypes = [W.HANDLE] + [C.POINTER(W.FILETIME)] * 4
    k.CloseHandle.argtypes = [W.HANDLE]
    d.DwmGetWindowAttribute.argtypes = [W.HWND, W.DWORD, W.LPVOID, W.DWORD]
    return u, k, d


def process_id(hwnd):
    pid = W.DWORD()
    api()[0].GetWindowThreadProcessId(hwnd, C.byref(pid))
    return pid.value


def identity(pid):
    k = api()[1]
    handle = k.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        path = C.create_unicode_buffer(32768)
        stamps = [W.FILETIME() for _ in range(4)]
        if (k.QueryFullProcessImageNameW(handle, 0, path, C.byref(W.DWORD(len(path))))
                and k.GetProcessTimes(handle, *(C.byref(t) for t in stamps))):
            start = (stamps[0].dwHighDateTime << 32) | stamps[0].dwLowDateTime
            if start and path.value:
                return path.value, start
    finally:
        k.CloseHandle(handle)
    return None


def kind(hwnd):
    name = C.create_unicode_buffer(256)
    if api()[0].GetClassNameW(hwnd, name, len(name)):
        return name.value
    return ""


def related(parent, candidate):
    """Exact executable, including its directory. A matching filename alone is insufficient."""
    return bool(parent and candidate and parent[0] == candidate[0])


def modal(window):
    """A disabled owner is never a focus target. Only disclose a uniquely owned native dialog."""
    hwnd, pid = map(int, window.split("."))
    u, _, d = api()
    if process_id(hwnd) != pid:
        return {"state": "window_changed"}
    if u.IsWindowEnabled(hwnd):
        return None
    hits = []

    @C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    def visit(child, _):
        if u.IsWindowVisible(child) and u.GetWindow(child, 4) == hwnd:
            hits.append(child)
        return True

    if not u.EnumWindows(visit, 0) or len(hits) != 1:
        return {"state": "owner_disabled"}
    child = hits[0]
    child_pid = process_id(child)
    cloaked = W.DWORD()
    if (kind(child) != "#32770" or not u.IsWindowEnabled(child) or u.IsIconic(child)
            or d.DwmGetWindowAttribute(child, 14, C.byref(cloaked), 4) != 0 or cloaked.value
            or not related(identity(pid), identity(child_pid))):
        return {"state": "unverified_dialog"}
    return {"state": "owned_dialog", "window": f"{child}.{child_pid}",
            "return_to": window, "cross_process": child_pid != pid}


def annotate(state):
    if not state.get("foreground") and state.get("window"):
        try:
            dialog = modal(state["window"])
        except (OSError, ValueError, AttributeError):
            return state
        if dialog:
            state["modal"] = dialog
    return state
