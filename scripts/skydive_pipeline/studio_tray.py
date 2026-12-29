"""One Windows notification icon per Studio process. Tk owns the message loop."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
import os
import time

from .studio_i18n import tr

CALLBACK = 0x8000 + 47
ID = 1
GUID = c.c_uint32 * 4
PTR, UINT, STR = c.c_void_p, w.UINT, w.LPCWSTR


class IconData(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("window", w.HWND), ("id", UINT), ("flags", UINT),
        ("callback", UINT), ("icon", w.HICON), ("tip", c.c_wchar * 128),
        ("state", w.DWORD), ("mask", w.DWORD), ("info", c.c_wchar * 256),
        ("version", UINT), ("title", c.c_wchar * 64), ("info_flags", w.DWORD),
        ("guid", GUID), ("balloon", w.HICON)]


class WindowClass(c.Structure):
    _fields_ = [("style", UINT), ("proc", PTR), ("class_extra", c.c_int),
                ("extra", c.c_int), ("instance", PTR), ("icon", PTR), ("cursor", PTR),
                ("brush", PTR), ("menu", STR), ("name", STR)]


def _api(lib, name, result, *args):
    method = getattr(lib, name)
    method.argtypes, method.restype = args, result
    return method


class Tray:
    def __init__(self, studio):
        self.studio = studio
        self.root = studio.root
        self.icon = self.window = self.atom = self.timer = None
        self.pending = None
        self.visible = self.closed = self.restart = self.modern = False
        self.retry = 0
        self.name = f"SkyUseStudioTray{os.getpid()}_{id(self)}"
        self.user = user = c.WinDLL("user32.dll", winmode=0x800)
        kernel = c.WinDLL("kernel32.dll", winmode=0x800)
        shell = c.WinDLL("shell32.dll", winmode=0x800)
        self.notify = _api(shell, "Shell_NotifyIconW", w.BOOL, w.DWORD, c.POINTER(IconData))
        self.module = _api(kernel, "GetModuleHandleW", PTR, STR)(None)
        self.taskbar = _api(user, "RegisterWindowMessageW", UINT, STR)("TaskbarCreated")
        self.default = _api(user, "DefWindowProcW", c.c_ssize_t, PTR, UINT, c.c_size_t, c.c_ssize_t)
        callback = c.WINFUNCTYPE(c.c_ssize_t, PTR, UINT, c.c_size_t, c.c_ssize_t)
        self.proc = callback(self._message)
        try:
            self._open()
        except BaseException:
            self.close()
            raise

    def _open(self):
        from .studio_launcher import _window_icon
        user = self.user
        wc = WindowClass(proc=c.cast(self.proc, PTR), instance=self.module, name=self.name)
        self.atom = _api(user, "RegisterClassW", w.ATOM, c.POINTER(WindowClass))(c.byref(wc))
        if not self.atom or not self.taskbar:
            raise OSError("Tray window unavailable")
        # A hidden top-level window receives Explorer's TaskbarCreated broadcast.
        create = _api(user, "CreateWindowExW", PTR, w.DWORD, STR, STR, w.DWORD,
                      c.c_int, c.c_int, c.c_int, c.c_int, PTR, PTR, PTR, PTR)
        self.window = create(0, self.name, "SkyUse", 0, 0, 0, 0, 0, None, None, self.module, None)
        if not self.window:
            raise OSError("Tray window unavailable")
        self.icon = _window_icon(user, 32)
        self.data = IconData(size=c.sizeof(IconData), window=self.window, id=ID,
                             flags=0x87, callback=CALLBACK, icon=self.icon, version=4)
        self._poll()

    def _message(self, hwnd, message, wp, lp):
        # Never touch Tk inside a foreign window procedure.
        if message == self.taskbar:
            self.restart = True
            return 0
        if message == CALLBACK:
            event = lp & 0xffff
            if (event in (0x400, 0x401) if self.modern else event in (0x202, 0x203)):
                self.pending = "open"
            elif event == (0x7b if self.modern else 0x205):
                self.pending = "menu"
            return 0
        return self.default(hwnd, message, wp, lp)

    def _notify(self, code):
        return bool(self.notify(code, c.byref(self.data)))

    def _poll(self):
        self.timer = None
        if self.closed:
            return
        s = self.studio
        active = s.job is not None
        tip = "SkyUse Studio" + ("    " + tr("Sitzung aktiv", "Session active") if active else "")
        if self.restart:
            self.visible, self.restart, self.retry = False, False, 0
        if self.visible and tip != self.data.tip:
            self.data.tip = tip
            self.visible = self._notify(1)
        if not self.visible and time.monotonic() >= self.retry:
            self.data.tip = tip
            self.visible = self._notify(0) or self._notify(1)
            self.modern = self.visible and self._notify(4)
            self.retry = time.monotonic() + 2
            if not self.visible and s.tray is self and self.root.state() == "withdrawn":
                self.show()
        if s.background_button.enabled != self.visible:
            s.background_button.set_enabled(self.visible)
        action, self.pending = self.pending, None
        try:
            if action == "open":
                self.show()
            elif action == "menu":
                self._menu()
        finally:
            if not self.closed and self.root.winfo_exists():
                self.timer = self.root.after(120, self._poll)

    def show(self):
        if self.studio.live.bar:
            self.studio.live.bar.dismiss()
        if self.root.state() in ("withdrawn", "iconic"):
            self.root.deiconify()
        focus = self.root.grab_current() or self.root
        focus.lift()
        focus.focus_force()
        return focus is self.root

    def hide(self):
        s = self.studio
        if not self.visible or self.root.grab_current() or s.closing:
            return
        if s.job:
            if s.operation == "live":
                s.live.open_bar()
                return
            if s.operation != "listen" or not s.listener.bar or not s.listener.bar.winfo_viewable():
                return
        self.root.withdraw()

    def _menu(self):
        s, user = self.studio, self.user
        modal = self.root.grab_current() is not None
        free = not modal and not s.closing
        active = s.job is not None
        entries = [
            (tr("Studio öffnen", "Open Studio"), self.show, True),
            (tr("In den Hintergrund", "Run in background"), self.hide,
             free and self.root.state() != "withdrawn" and (not active or s.operation in ("listen", "live"))),
            None,
            (tr("Nur Stimme öffnen", "Open voice only"), lambda: self.show() and s.go("listen"), free and not active),
            (tr("Mikrofon testen", "Test microphone"), lambda: self.show() and s.headset(), free and not active),
            (tr("Sitzung stoppen", "Stop session"), s.stop, active),
            None,
            (tr("Über SkyUse", "About SkyUse"), lambda: self.show() and s.about(), free),
            (tr("Nach Updates suchen", "Check for updates"), lambda: self.show() and s.about(True), free),
            None,
            (tr("Beenden", "Quit"), s.close, free),
        ]
        menu = _api(user, "CreatePopupMenu", PTR)()
        if not menu:
            self.show()
            return
        try:
            append = _api(user, "AppendMenuW", w.BOOL, PTR, UINT, c.c_size_t, STR)
            for i, row in enumerate(entries, 1):
                if row is None:
                    append(menu, 0x800, 0, None)
                else:
                    append(menu, 0 if row[2] else 1, i, row[0])
            pos = w.POINT()
            _api(user, "GetCursorPos", w.BOOL, c.POINTER(w.POINT))(c.byref(pos))
            _api(user, "SetForegroundWindow", w.BOOL, PTR)(self.window)
            track = _api(user, "TrackPopupMenuEx", UINT, PTR, UINT, c.c_int, c.c_int, PTR, PTR)
            index = track(menu, 0x182, pos.x, pos.y, self.window, None)
            _api(user, "PostMessageW", w.BOOL, PTR, UINT, c.c_size_t, c.c_ssize_t)(self.window, 0, 0, 0)
        finally:
            _api(user, "DestroyMenu", w.BOOL, PTR)(menu)
        if 1 <= index <= len(entries):
            row = entries[index-1]
            if row and row[2]:
                row[1]()

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.timer:
            self.root.after_cancel(self.timer)
        if hasattr(self, "data"):
            self._notify(2)
        if self.window:
            _api(self.user, "DestroyWindow", w.BOOL, PTR)(self.window)
        if self.icon:
            _api(self.user, "DestroyIcon", w.BOOL, PTR)(self.icon)
        if self.atom:
            _api(self.user, "UnregisterClassW", w.BOOL, STR, PTR)(self.name, self.module)
        self.proc = None
