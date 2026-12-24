"""Local native panel for a single authorized, visible desktop comparison on Windows.

The fixture handles its own controls only. It records button events and exact
matches to the two public test strings. It never writes arbitrary input text.
The window closes after 15 min or on the owner's stop request.
"""
import argparse
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import time

TITLE = "SkyUse Input Lab"
BUTTONS = ("Nord", "Ost", "West", "Sued", "Mitte", "Lila", "Eingabe")
TRIALS = (("Nord", "Sued", "West", "Mitte", "Lila", "Ost", "Eingabe", "Rosa 42"),
          ("Lila", "West", "Ost", "Nord", "Mitte", "Sued", "Eingabe", "Café 17"))


def run(events, stop):
    import tkinter as tk
    u = C.WinDLL("user32", use_last_error=True)
    u.SetThreadDpiAwarenessContext(C.c_void_p(-4))
    u.CreateWindowExW.restype = W.HWND
    u.CreateWindowExW.argtypes = [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int,
                                  C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p]
    u.SetFocus.argtypes = [W.HWND]
    u.SetWindowTextW.argtypes = [W.HWND, W.LPCWSTR]
    u.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
    u.SendMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    gdi = C.WinDLL("gdi32")
    gdi.CreateFontW.restype = W.HANDLE
    font = gdi.CreateFontW(-26, 0, 0, 0, 500, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
    root = tk.Tk()
    root.title(TITLE)
    root.geometry("1000x504+340+220")
    root.resizable(False, False)
    root.configure(background="#132435")
    tk.Label(root, text="SKYUSE     /     COMPUTER USE", bg="#132435", fg="#ff92bf",
             font=("Segoe UI", -21, "bold")).place(x=34,y=20)
    tk.Label(root, text="Neutrales Testfenster", bg="#132435", fg="#f7fafc",
             font=("Segoe UI", -36, "bold")).place(x=32,y=55)
    root.update()
    parent = root.winfo_id()

    def control(kind, name, ident, x, y, w, h):
        child = u.CreateWindowExW(0x200 if kind == "EDIT" else 0, kind, name,
            0x50010000 | (0x80 if kind == "EDIT" else 0), x,y,w,h,parent,ident,0,None)
        if not child:
            raise C.WinError(C.get_last_error())
        u.SendMessageW(child, 0x30, font, 1)
        return child

    for i, caption in enumerate(BUTTONS[:-1]):
        control("BUTTON", caption, 200+i, 36+315*(i%3), 130+90*(i//3), 295, 74)
    control("BUTTON", BUTTONS[-1], 206, 36, 331, 295, 60)
    edit = control("EDIT", "", 220, 351, 331, 609, 60)
    label = control("STATIC", "Bereit", 230, 36, 428, 924, 45)
    hits = 0
    matched = False
    start = time.perf_counter()
    log = events.open("x", encoding="utf-8", buffering=1)

    def report(event):
        log.write(json.dumps({"event": event, "ms": round(1000*(time.perf_counter()-start), 3)})+"\n")
        u.SetWindowTextW(label, f"{hits:02d}   /   {event}")

    callback = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
    setproc = u.SetWindowLongPtrW
    setproc.argtypes = [W.HWND, C.c_int, C.c_void_p]
    setproc.restype = C.c_void_p
    forward = u.CallWindowProcW
    forward.argtypes = [C.c_void_p, W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    forward.restype = C.c_ssize_t

    @callback
    def dispatch(hwnd, msg, w, l):
        nonlocal hits, matched
        if msg == 0x111 and l:
            ident, code = w & 65535, w >> 16
            if 200 <= ident <= 206 and code == 0:
                hits += 1
                report(BUTTONS[ident-200])
                if ident == 206:
                    u.SetWindowTextW(edit, "")
                    matched = False
                    u.SetFocus(edit)
            elif ident == 220 and code == 0x300 and not matched:
                data = C.create_unicode_buffer(128)
                u.GetWindowTextW(edit, data, len(data))
                if data.value in (TRIALS[0][-1], TRIALS[1][-1]):
                    matched = True
                    report("Text A" if data.value == TRIALS[0][-1] else "Text B")
        return forward(old, hwnd, msg, w, l)

    old = setproc(parent, -4, dispatch)
    if not old:
        raise C.WinError(C.get_last_error())

    def close():
        setproc(parent, -4, old)
        root.destroy()

    def check():
        if stop.is_file() or time.perf_counter()-start >= 900:
            close()
        else:
            root.after(350, check)

    root.protocol("WM_DELETE_WINDOW", close)
    root.after(350, check)
    try:
        root.mainloop()
    finally:
        log.close()
        gdi.DeleteObject(W.HANDLE(font))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--events", type=Path, required=True)
    parser.add_argument("--stop", type=Path, required=True)
    args = parser.parse_args()
    if args.events.exists() or args.stop.exists():
        parser.error("Provide fresh run paths.")
    print(f"{TITLE} (PID {os.getpid()})",flush=True)
    run(args.events, args.stop)
