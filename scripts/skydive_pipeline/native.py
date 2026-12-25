"""Windows Graphics Capture and guarded input through the existing Skydive DLL."""
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import re
import threading
from .motion import library


def stream_error(cmd, result):
    """Keep capture consent distinct from an input or UI Automation refusal."""
    if cmd in ("open","switch") and result.get("hresult") in (-2147024891,0x80070005):
        return ("Windows hat die Fensteraufnahme verweigert (0x80070005). "
                "Datenschutzeinstellungen für die Bildschirmaufnahme, Richtlinien und Fensterschutz prüfen.")
    return result["error"]


class Native:
    def __init__(self,appearance=None):
        self.appearance=appearance
        self.dll = library("stream-31.dll")
        self.dll.sky_call.argtypes = [C.c_wchar_p]
        self.dll.sky_call.restype = C.c_wchar_p
        self.dll.sky_watch.argtypes = [C.c_int]
        self.dll.sky_watch.restype = C.c_int
        self.dll.sky_frame.argtypes = [C.c_uint, C.c_uint, C.c_void_p]
        self.dll.sky_frame.restype = C.c_int
        self.k = C.WinDLL("kernel32", use_last_error=True)
        self.k.CreateEventW.argtypes = [C.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR]
        self.k.CreateEventW.restype = W.HANDLE
        self.k.CloseHandle.argtypes = [W.HANDLE]
        self.k.WaitForSingleObject.argtypes = [W.HANDLE,W.DWORD]
        self.k.WaitForSingleObject.restype = W.DWORD
        self.event = self.hud = self.thread = None
        self.done = threading.Event()
        self.opened = False

    def call(self, cmd, **args):
        r = json.loads(self.dll.sky_call(json.dumps(dict(cmd=cmd, **args), allow_nan=False)))
        if "error" in r:
            raise RuntimeError(stream_error(cmd,r))
        if cmd=="send":
            point=r.pop("pointer",None)
            if self.hud and point:self.hud.pointer.show(args["kind"],point)
        if cmd in ("keyboard","chord","switch") and self.hud:self.hud.pointer.clear()
        return r

    def open(self, window, activate=False):
        from .session_access import check_update_lock
        check_update_lock()
        if not re.fullmatch(r"[1-9]\d{0,9}\.[1-9]\d{0,9}", window):
            raise ValueError("Ungültige Fensterkennung.")
        hwnd, pid = map(int, window.split("."))
        C.set_last_error(0)
        self.event = self.k.CreateEventW(None, True, False, r"Local\SkyDiveLocal.Stop.v1")
        if not self.event:
            raise C.WinError(C.get_last_error())
        if C.get_last_error() == 183:
            self.k.CloseHandle(self.event)
            self.event = None
            raise RuntimeError("Steuerung belegt. Keine fremde Sitzung beenden.")
        try:
            check_update_lock()
            if self.call("desktop")["desktop"] != "interactive":
                raise RuntimeError("Desktop ist gesperrt oder inaktiv.")
            # Reuse the existing non-activating status pill.
            import sys
            sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
            from indicator import Indicator
            self.hud = Indicator(hwnd, lambda: "live",self.appearance)
            r = self.call("open", hwnd=hwnd, pid=pid, activate=activate, indicator=True)
            self.opened = True
            self.thread = threading.Thread(target=self._watch, daemon=True)
            self.thread.start()
            return r
        except BaseException:
            self.close()
            raise

    def _watch(self):
        while not self.done.wait(.008):
            # Existing DLL releases held input on Esc, focus loss or pointer takeover.
            requested=self.k.WaitForSingleObject(self.event,0)==0
            if self.dll.sky_watch(requested) or not self.hud or not self.hud.hwnd:
                self.done.set()
                if self.hud:
                    self.hud.stop()
                return

    def check(self):
        if self.done.is_set() or self.dll.sky_watch(0):
            # The native guard knows the reason (focus, desktop, user stop, or stream).
            self.call("stats")
            raise RuntimeError("SkyUse-Sitzung wurde beendet.")

    def arm(self):
        self.check()
        self.call("arm")

    def activity(self, name):
        if self.hud:
            self.hud.activity_for(name)

    def focus(self, window):
        self.check()
        hwnd, pid = map(int, window.split("."))
        result = self.call("switch", hwnd=hwnd, pid=pid, activate=True)
        if self.hud:
            self.hud.move(hwnd)
        return result

    def context(self, window):
        hwnd, pid = map(int, window.split("."))
        u = C.WinDLL("user32")
        u.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
        actual = W.DWORD()
        u.GetWindowThreadProcessId(hwnd, C.byref(actual))
        if actual.value != pid:
            raise RuntimeError("Fenster wurde geschlossen oder ersetzt.")
        self.k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
        self.k.OpenProcess.restype = W.HANDLE
        self.k.QueryFullProcessImageNameW.argtypes = [W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD)]
        handle=self.k.OpenProcess(0x1000, False, pid)
        if not handle:
            raise RuntimeError("Prozesskontext ist nicht lesbar.")
        try:
            buf=C.create_unicode_buffer(32768)
            size=W.DWORD(len(buf))
            if not self.k.QueryFullProcessImageNameW(handle,0,buf,C.byref(size)):
                raise RuntimeError("Prozessname ist nicht lesbar.")
            return {"window":window,"app":Path(buf.value).name.casefold()}
        finally:
            self.k.CloseHandle(handle)

    def frame(self, generation=0, serial=0):
        packet = bytearray(8 + 320 * 192 * 4)
        buf = (C.c_char * len(packet)).from_buffer(packet)
        result = self.dll.sky_frame(generation, serial, buf)
        if result < 0:
            raise RuntimeError(f"GPU-Bildstrom unterbrochen (0x{result & 0xffffffff:08x}).")
        if not result:
            return None
        import struct
        gen, seq = struct.unpack_from("<II", packet)
        return gen, seq, bytes(packet[8:])

    def close(self):
        self.done.set()
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(.3)
        try:
            if self.opened:
                self.call("close")
        finally:
            if self.hud:
                self.hud.stop()
            if self.event:
                self.k.CloseHandle(self.event)
            self.opened = False
            self.event = self.hud = None
