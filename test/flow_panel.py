"""Non-activating cross-process Windows lab. No network, file picker or message submission."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from background_panel import U, C, W, WNDPROC

TEXT = "Ein Entwurf 🧪\n\n" + chr(96)*3 + "python\n" + "print('Grüße')\n"*22 + chr(96)*3
U.IsWindow.argtypes = [W.HWND]
U.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]


def run(folder, owner=None):
    dialog = owner is not None
    status = dict(activations=0, keys=0, edits=0, exact=False, opens=0, chosen=0, presses=0)
    title = "Open" if dialog else "SkyUse draft lab " + str(os.getpid())
    width, height = (530, 210) if dialog else (620, 438)
    win = U.CreateWindowExW(0x08000000, "#32770" if dialog else "STATIC", title, 0x82c00000,
                            80, 120, width, height, owner, None, None, None)
    if not win:
        raise C.WinError(C.get_last_error())
    outcome = folder / ("picker.json" if dialog else "result.json")
    status["window"] = str(win) + "." + str(os.getpid())
    child = None
    due = None
    exit_at = None

    def save():
        part = outcome.with_suffix(".part")
        part.write_text(json.dumps(status))
        part.replace(outcome)

    def widget(cls, text, key, x, y, w, h, style=0):
        control = U.CreateWindowExW(0, cls, text, 0x50000000 | style, x, y, w, h, win, key, None, None)
        if not control:
            raise C.WinError(C.get_last_error())
        return control

    @WNDPROC
    def track_write(hwnd, message, wp, lp):
        if message == 0x000C:
            status["set_calls"] = status.get("set_calls", 0) + 1
        return U.CallWindowProcW(previous_edit, hwnd, message, wp, lp)

    def contents():
        buf = C.create_unicode_buffer(8193)
        U.GetWindowTextW(field, buf, len(buf))
        return buf.value.replace("\r\n","\n")

    @WNDPROC
    def handler(hwnd, message, wp, lp):
        nonlocal due, exit_at, child
        if message == 6 and wp & 0xFFFF:
            status["activations"] += 1
        if message == 0x111:
            key, event = wp & 0xFFFF, wp >> 16
            if event == 0x300 and key in (0x480, 202):
                status["edits"] += 1
                status["exact"] = contents() == (str(folder/"Fixture.txt") if dialog else TEXT)
                if not dialog and status["exact"]:
                    U.SetWindowTextW(marker, "Draft confirmed")
            elif dialog and event == 0 and key == 1 and lp == opened:
                status["opens"] += 1
                exit_at = time.monotonic() + .03
            elif not dialog and event == 0 and key == 201:
                status["presses"] += 1
                due = time.monotonic() + .09
            elif not dialog and event == 0 and key == 203 and child is None:
                status["opens"] += 1
                U.EnableWindow(win, False)
                child = subprocess.Popen([sys.executable, "-I", "-B", __file__, str(folder), str(win)],
                                         creationflags=subprocess.CREATE_NO_WINDOW)
            return 0
        return U.CallWindowProcW(old, hwnd, message, wp, lp)

    try:
        if dialog:
            widget("STATIC", "File name", 112, 16, 20, 118, 24)
            field = widget("EDIT", "", 0x480, 125, 17, 360, 32, 0x00810080)
            opened = widget("BUTTON", "Open", 1, 359, 80, 128, 45, 1)
        else:
            widget("BUTTON", "Lab room", 200, 16, 15, 154, 38)
            widget("BUTTON", "Prepare", 201, 188, 15, 140, 38)
            marker = widget("BUTTON", "Waiting", 204, 345, 15, 223, 38)
            widget("BUTTON", "Add file", 203, 16, 73, 154, 40)
            attached = widget("BUTTON", "No attachment", 205, 190, 73, 375, 40)
            widget("STATIC", "Draft message", 109, 24, 224, 158, 30)
            field = widget("EDIT", "", 202, 200, 137, 364, 210, 0x00811044)
        previous_edit = U.SetWindowLongPtrW(field, -4, C.cast(track_write, C.c_void_p))
        if not previous_edit:
            raise C.WinError(C.get_last_error())
        old = U.SetWindowLongPtrW(win, -4, C.cast(handler, C.c_void_p))
        if not old or not U.SetWindowPos(win, 1, 80, 120, width, height, 0x0050):
            raise C.WinError(C.get_last_error())
        msg, last = W.MSG(), None
        deadline = time.monotonic() + (30 if dialog else 420)
        while time.monotonic() < deadline and not (folder/"stop").exists():
            U.MsgWaitForMultipleObjectsEx(0, None, 12, 0x04FF, 0x0004)
            while U.PeekMessageW(C.byref(msg), None, 0, 0, 1):
                if msg.message in (0x100,0x101,0x102):
                    status["keys"] += 1
                U.TranslateMessage(C.byref(msg))
                U.DispatchMessageW(C.byref(msg))
            # A multiline Win32 EDIT can accept WM_SETTEXT without EN_CHANGE.
            # Check its exact value as well as counting the notifications.
            if not dialog and not status["exact"] and contents() == TEXT:
                status["exact"] = True
                U.SetWindowTextW(marker, "Draft confirmed")
            if due and time.monotonic() >= due:
                U.SetWindowTextW(marker,"Prepared")
                due = None
            if child is not None and child.poll() is not None:
                child = None
                U.EnableWindow(win, True)
                if (folder/"picker.json").exists():
                    picked = json.loads((folder/"picker.json").read_bytes())
                    if picked["opens"] == 1 and picked["exact"] and not picked["activations"]:
                        status["chosen"] += 1
                        U.SetWindowTextW(attached,"Fixture.txt")
            if U.GetForegroundWindow() == win:
                status["activations"] += 1
            if last != status:
                save()
                last = status.copy()
            if status["activations"] or (exit_at and time.monotonic() >= exit_at):
                break
    finally:
        U.DestroyWindow(win)
        if child is not None:
            (folder/"stop").touch()
            child.wait(timeout=4)


if __name__ == "__main__":
    path = Path(sys.argv[1])
    path.mkdir(exist_ok=True)
    if len(sys.argv) == 2:
        (path/"Fixture.txt").write_text("Local SkyUse fixture only.", encoding="utf-8")
    run(path, int(sys.argv[2]) if len(sys.argv) == 3 else None)
