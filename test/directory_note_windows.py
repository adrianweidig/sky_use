"""SkyUse Practice Note with standard Windows controls. Optional +X+Y and --events."""
import argparse
import ctypes as C
from ctypes import wintypes as W
import json
import re
import sys


def run(position, events):
    import tkinter as tk

    user = C.WinDLL("user32", use_last_error=True)
    gdi = C.WinDLL("gdi32", use_last_error=True)
    common = C.WinDLL("comctl32", use_last_error=True)

    def api(dll, name, result, *args):
        fn = getattr(dll, name)
        fn.restype, fn.argtypes = result, args
        return fn

    create = api(user, "CreateWindowExW", W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
                 C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p)
    send = api(user, "SendMessageW", C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
    get_text = api(user, "GetWindowTextW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
    text_length = api(user, "GetWindowTextLengthW", C.c_int, W.HWND)
    active = api(user, "GetActiveWindow", W.HWND)
    focus = api(user, "GetFocus", W.HWND)
    set_focus = api(user, "SetFocus", W.HWND, W.HWND)
    ancestor = api(user, "GetAncestor", W.HWND, W.HWND, W.UINT)
    make_font = api(gdi, "CreateFontW", W.HANDLE, *([C.c_int] * 5), *([W.DWORD] * 8), W.LPCWSTR)
    delete = api(gdi, "DeleteObject", W.BOOL, W.HANDLE)
    proc = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM, C.c_size_t, C.c_size_t)
    attach = api(common, "SetWindowSubclass", W.BOOL, W.HWND, proc, C.c_size_t, C.c_size_t)
    detach = api(common, "RemoveWindowSubclass", W.BOOL, W.HWND, proc, C.c_size_t)
    forward = api(common, "DefSubclassProc", C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
    dpi = api(user, "SetThreadDpiAwarenessContext", C.c_void_p, C.c_void_p)
    dpi(C.c_void_p(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2

    root = tk.Tk()
    root.title("SkyUse Practice Note")
    root.geometry("600x480" + position)
    root.resizable(False, False)
    navy, white, pink, mint = "#090c16", "#f7f8ff", "#ff93c4", "#78ebcf"
    root.configure(bg=navy)

    def label(text, color, size, x, y, width, height, anchor="w", weight="bold"):
        widget = tk.Label(root, text=text, fg=color, bg=navy, font=("Segoe UI", -size, weight),
                          anchor=anchor, bd=0, padx=0, pady=0)
        widget.place(x=x, y=y, width=width, height=height)
        return widget

    label("SkyUse", pink, 34, 44, 28, 300, 56)
    status = label("Draft", white, 26, 400, 32, 156, 48, "e")
    tk.Frame(root, bg="#272d40").place(x=44, y=110, width=512, height=1)
    label("Message", white, 26, 44, 140, 512, 40)
    label("Closing this window clears your text.", "#bac4d9", 17, 44, 392, 512, 40, "center", "normal")
    parent = root.winfo_id()
    font = make_font(-27, 0, 0, 0, 600, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")

    def control(kind, caption, ident, y, height):
        # WS_CHILD | WS_VISIBLE | WS_TABSTOP. The edit is a plain single line.
        style = 0x50010000 | (0x80 if kind == "EDIT" else 0)
        child = create(0x200 if kind == "EDIT" else 0, kind, caption, style,
                       44, y, 512, height, parent, ident, None, None)
        if not child:
            raise C.WinError(C.get_last_error())
        send(child, 0x0030, font, 1)  # WM_SETFONT
        return child

    def report(save):
        buf = C.create_unicode_buffer(text_length(edit) + 1)
        get_text(edit, buf, len(buf))
        value = buf.value
        saved = save and bool(value.strip())
        status.configure(text="Saved" if saved else "Draft", fg=mint if saved else white)
        if events:
            print(json.dumps(dict(chars=len(value), saved=saved, match=value == "Launch day")),
                  file=sys.stderr, flush=True)

    @proc
    def dispatch(hwnd, message, wparam, lparam, subclass, data):
        if message == 0x0082:  # WM_NCDESTROY
            detach(hwnd, dispatch, subclass)
        elif message == 0x0111:  # WM_COMMAND from one of our two children
            ident, code = wparam & 0xffff, (wparam >> 16) & 0xffff
            changed = lparam == edit and ident == 220 and code == 0x0300  # EN_CHANGE
            clicked = lparam == button and ident == 221 and code == 0  # BN_CLICKED
            if changed or clicked:
                try:
                    report(clicked)
                except (OSError, tk.TclError):
                    root.quit()
                return 0
        return forward(hwnd, message, wparam, lparam)

    def initial_focus(event):
        # Only move focus within our already activated top-level window.
        owner = ancestor(parent, 2)  # GA_ROOT
        if event.widget is root and owner and active() == owner and focus() in (parent, owner):
            root.unbind("<FocusIn>", binding)
            set_focus(edit)

    try:
        if not font:
            raise C.WinError(C.get_last_error())
        edit = control("EDIT", "", 220, 194, 74)
        button = control("BUTTON", "Save note", 221, 300, 70)
        if not attach(parent, dispatch, 1, 0):
            raise RuntimeError("Could not receive practice window events.")
        binding = root.bind("<FocusIn>", initial_focus, add="+")
        report(False)
        root.protocol("WM_DELETE_WINDOW", root.quit)
        root.mainloop()
    finally:
        root.destroy()  # Destroy the child windows before releasing their shared font.
        if font:
            delete(font)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("position", nargs="?", default="", metavar="+X+Y")
    parser.add_argument("--events", action="store_true", help="Report counts and checks only on stderr.")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("This practice window requires Windows.")
    if args.position and not re.fullmatch(r"\+[0-9]{1,5}\+[0-9]{1,5}", args.position):
        parser.error("Use a position such as +40+40.")
    run(args.position, args.events)
