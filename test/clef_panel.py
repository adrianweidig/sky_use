"""Neutral Windows fixture for the local SkyUse/Clef integration test.

No injection or capture. A and B have constant automation names. Only the
rendered dot identifies the target. An incorrect click ends the sequence.
"""
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from background_panel import U, C, W, WNDPROC

G = C.WinDLL("gdi32")
G.CreateSolidBrush.restype = G.SelectObject.restype = W.HANDLE
G.SelectObject.argtypes = [W.HDC, W.HANDLE]
G.DeleteObject.argtypes = [W.HANDLE]
G.Ellipse.argtypes = [W.HDC] + [C.c_int] * 4
G.TextOutW.argtypes = [W.HDC, C.c_int, C.c_int, W.LPCWSTR, C.c_int]
G.SetBkMode.argtypes = [W.HDC, C.c_int]
U.FillRect.argtypes = [W.HDC, C.POINTER(W.RECT), W.HBRUSH]
U.InvalidateRect.argtypes = [W.HWND, C.c_void_p, W.BOOL]
U.UpdateWindow.argtypes = [W.HWND]
U.MonitorFromPoint.argtypes = [W.POINT, W.DWORD]
U.MonitorFromPoint.restype = W.HANDLE
U.GetMonitorInfoW.argtypes = [W.HANDLE, C.c_void_p]
U.GetPhysicalCursorPos.argtypes = [C.POINTER(W.POINT)]
U.IsWindow.argtypes = [W.HWND]


class Monitor(C.Structure):
    _fields_ = [("size", W.DWORD), ("full", W.RECT), ("work", W.RECT), ("flags", W.DWORD)]


class Item(C.Structure):
    _fields_ = [(k, W.UINT) for k in ("kind","id","index","action","state")] + [
        ("window", W.HWND), ("dc", W.HDC), ("box", W.RECT), ("data", C.c_size_t)]


def run(folder, interactive=False):
    folder.mkdir(exist_ok=False)
    pid = os.getpid()
    pt = W.POINT()
    info = Monitor(C.sizeof(Monitor))
    if not U.GetPhysicalCursorPos(C.byref(pt)) or not U.GetMonitorInfoW(
            U.MonitorFromPoint(pt, 2), C.byref(info)):
        raise C.WinError()
    wa = info.work
    x = min(max(pt.x - 320, wa.left), wa.right - 640)
    y = min(max(pt.y - 150, wa.top), wa.bottom - 300)
    name = f"SkyUse Clef Lab {pid}"
    win = U.CreateWindowExW(0, "STATIC", name, 0x82000000, x, y, 640, 300, None, None, None, None)
    if not win:
        raise C.WinError(C.get_last_error())
    sequence = "ABBAABABBA"
    data = {"window": f"{win}.{pid}", "name": name, "events": [], "wrong": 0, "double": 0}
    brushes = [G.CreateSolidBrush(rgb) for rgb in (0xDDD3CC, 0xFF5112)]

    def save():
        f = folder / "state.part"
        f.write_text(json.dumps(data), encoding="utf-8")
        f.replace(folder / "state.json")

    def child(cls, label, ident, cx, cy, width, height, style=0):
        obj = U.CreateWindowExW(0, cls, label, 0x50000000 | style, cx, cy, width, height,
                                win, ident, None, None)
        if not obj:
            raise C.WinError(C.get_last_error())
        return obj

    def target():
        i = len(data["events"])
        return sequence[i] if i < len(sequence) and not data["wrong"] else None

    @WNDPROC
    def handler(hwnd, msg, wp, lp):
        if msg == 0x2B and wp in (101, 102):  # WM_DRAWITEM
            item = Item.from_address(lp)
            label = "AB"[wp - 101]
            U.FillRect(item.dc, C.byref(item.box), brushes[0])
            G.SetBkMode(item.dc, 1)
            G.TextOutW(item.dc, 12, 8, label, 1)
            if label == target():
                old_brush = G.SelectObject(item.dc, brushes[1])
                G.Ellipse(item.dc, 78, 28, 122, 72)
                G.SelectObject(item.dc, old_brush)
            return 1
        if msg == 0x111 and wp >> 16 == 5 and (wp & 0xFFFF) in (101, 102):
            data["double"] += 1
            save()
            return 0
        if msg == 0x111 and wp in (101, 102) and lp == buttons[wp - 101]:
            began = time.perf_counter()
            label = "AB"[wp - 101]
            event = {"button": label, "expected": target()}
            data["wrong"] += int(label != target())
            data["events"].append(event)
            U.SetWindowTextW(result, "Miss" if data["wrong"] else f'Done {len(data["events"])}')
            for control in [*buttons, result]:
                U.InvalidateRect(control, None, False)
                U.UpdateWindow(control)
            C.windll.dwmapi.DwmFlush()
            event["paint_ms"] = round((time.perf_counter()-began)*1000, 2)
            save()
            return 0
        return U.CallWindowProcW(original, hwnd, msg, wp, lp)

    try:
        original = U.SetWindowLongPtrW(win, -4, handler)
        if not original:
            raise C.WinError(C.get_last_error())
        child("STATIC", "SkyUse     Clef Flash     Bildtest", 100, 36, 16, 490, 38)
        buttons = [child("BUTTON", lbl, 101+i, 90+i*260, 100, 200, 100, 11)
                   for i, lbl in enumerate("AB")]
        result = child("BUTTON", "Ready", 103, 210, 230, 220, 48)
        pulse = child("STATIC", "", 104, 0, 292, 24, 8, 4)
        if interactive:
            U.ShowWindow.argtypes = [W.HWND, C.c_int]
            U.ShowWindow(win, 5)
        else:
            U.SetWindowPos(win, 1, x, y, 640, 300, 0x50)  # Bottom without activation.
        save()
        end = time.monotonic() + 210
        msg = W.MSG()
        tick = 0
        while U.IsWindow(win) and time.monotonic() < end and not (folder/"stop").exists():
            while U.PeekMessageW(C.byref(msg), None, 0, 0, 1):
                U.TranslateMessage(C.byref(msg))
                U.DispatchMessageW(C.byref(msg))
            # New presentation outside both regions, even if the buttons stay still.
            now = int(time.monotonic()*40)
            if tick != now:
                tick = now
                U.SetWindowPos(pulse, None, (tick*4)%616, 292, 24, 8, 0x14)
            # Dispatch synchronous UIA requests immediately. Polling with sleep
            # adds one sleep interval to every cross-process window message.
            U.MsgWaitForMultipleObjectsEx(0, None, 12, 0x04FF, 0x0004)
    finally:
        U.DestroyWindow(win)
        for brush in brushes:
            G.DeleteObject(brush)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2:] == ['--interactive'])
