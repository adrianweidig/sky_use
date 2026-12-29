"""Windows physical display geometry and in-memory BGRX sampling for a Live reader."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import struct
import subprocess

from . import session_access


class _Monitor:
    """One exact output under the existing reader's stop event. No monitor discovery."""
    def __init__(self, dll, event, device, bounds):
        prefix,sep,_ = device.partition("/")
        if not (event and sep and prefix.isascii() and prefix.isdigit()
                and len(prefix)<=20 and 0<int(prefix)<1<<(8*C.sizeof(C.c_void_p))):
            raise RuntimeError("screen_binding")
        self.scope = device,tuple(bounds)
        self.token = 0
        self.closed = False
        self.method = "gdi"
        # Older SkyUse builds have no duplication entry point. A failed
        # in-progress read must never fall back to another capture method.
        open_monitor = getattr(dll,"sky_display_open",None)
        if open_monitor is None:
            return
        self._read,self._close=dll.sky_display_read,dll.sky_display_close
        ptr,u32=C.c_void_p,C.c_uint32
        open_monitor.argtypes=[ptr,ptr,C.POINTER(W.RECT),C.POINTER(u32)]
        open_monitor.restype=C.c_int32
        self._read.argtypes=[u32,u32,u32,ptr,u32]
        self._read.restype=C.c_int32
        self._overview=getattr(dll,"sky_display_overview",self._read)
        self._overview.argtypes=self._read.argtypes
        self._overview.restype=self._read.restype
        self._close.argtypes=[u32]
        self._close.restype=None
        x,y,w,h=bounds
        rect=W.RECT(x,y,x+w,y+h)
        token=u32()
        code=open_monitor(int(prefix),event,C.byref(rect),C.byref(token))
        if code==0 and not token.value:
            return
        if code!=1 or not token.value:
            raise RuntimeError("screen_unavailable")
        self.method="dxgi"
        self.token=token.value

    def close(self):
        self.closed=True
        if self.token:
            self._close(self.token)
            self.token=0

    def sample(self,device,bounds,size,legacy,*,overview=False):
        if self.closed or self.scope!=(device,tuple(bounds)):
            self.close()
            raise RuntimeError("screen_changed")
        w,h=size
        if (type(w) is not int or type(h) is not int or not 1<=w<=bounds[2]
                or not 1<=h<=bounds[3] or w*h>36_000_000):
            raise ValueError("screen_size")
        if self.method=="gdi":
            return legacy(bounds,size)
        length=w*h*4
        data=(C.c_ubyte*length)()
        try:
            read=self._overview if overview else self._read
            if read(self.token,w,h,data,length)!=1:
                raise RuntimeError("screen_capture_failed")
            return bytes(data)
        except BaseException:
            self.close()
            raise
        finally:
            C.memset(data,0,length)


class Windows:
    def __init__(self):
        # Import no desktop engine and create no HWND during source discovery.
        import indicator as ui
        self.ui = ui
        class MonitorInfo(ui.Monitor):
            _fields_ = [("device", W.WCHAR * 32)]
        self.monitor_info = MonitorInfo
        api, ptr, integer = ui.api, C.c_void_p, C.c_int
        self.callback = C.WINFUNCTYPE(W.BOOL, ptr, ptr, C.POINTER(W.RECT), W.LPARAM)
        user = C.WinDLL("user32.dll", winmode=0x800, use_last_error=True)
        self.dpi = api(user, "SetThreadDpiAwarenessContext", ptr, ptr)
        self.enumerate = api(user, "EnumDisplayMonitors", W.BOOL, ptr, ptr, self.callback, W.LPARAM)
        self.key = api(user, "GetAsyncKeyState", C.c_short, integer)
        self.get_dc = api(user, "GetDC", ptr, ptr)
        self.release_dc = api(user, "ReleaseDC", integer, ptr, ptr)
        self.mode = api(ui.G, "SetStretchBltMode", integer, ptr, integer)
        self.origin = api(ui.G, "SetBrushOrgEx", W.BOOL, ptr, integer, integer, ptr)
        self.stretch = api(ui.G, "StretchBlt", W.BOOL, ptr, integer, integer, integer, integer,
                           ptr, integer, integer, integer, integer, W.DWORD)
        self.flush = api(ui.G, "GdiFlush", W.BOOL)
        self.create = api(ui.K, "CreateEventW", ptr, ptr, W.BOOL, W.BOOL, W.LPCWSTR)
        self.wait = api(ui.K, "WaitForSingleObject", W.DWORD, ptr, W.DWORD)
        self.event = None
        self._monitor = None
        self.sampling = "gdi"

    @contextmanager
    def _physical(self):
        previous = self.ui.checked(self.dpi(-4))  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        try:
            yield
        finally:
            self.ui.checked(self.dpi(previous))

    def monitors(self):
        result = []

        @self.callback
        def display(handle, _dc, _rect, _context):
            info = self.monitor_info(C.sizeof(self.monitor_info))
            if not self.ui.infoOf(handle, C.byref(info)):
                return False
            box = info.box
            result.append((f"{handle}/{info.device}", bool(info.flags & 1),
                           (box.left, box.top, box.right - box.left, box.bottom - box.top)))
            return True

        with self._physical():
            self.ui.checked(self.enumerate(None, None, display, 0))
        return result

    def reserve(self):
        session_access.check_update_lock()
        self.event = self.ui.checked(self.create(None, True, False, session_access.OBSERVERS_EVENT))
        try:
            session_access.check_update_lock()
        except BaseException:
            self.close()
            raise

    def active(self):
        from engine import native
        return native("desktop").get("desktop") == "interactive"

    def cancelled(self):
        # Only read Esc and the shared readers' emergency signal. Never reset or signal it.
        return self.wait(self.event, 0) != 258 or bool(self.key(0x1B) & 0x8000)

    def close(self):
        if getattr(self,"_monitor",None) is not None:
            self._monitor.close()
            self._monitor=None
        if self.event:
            self.ui.closeSlot(self.event)
            self.event = None

    def overview_monitor(self, device, bounds, size):
        return self.read_monitor(device,bounds,size,overview=True)

    def read_monitor(self, device, bounds, size, *, overview=False):
        """Only for a single monitor explicitly selected on DesktopSource."""
        if not self.event or self.cancelled():
            raise RuntimeError("screen_stopped")
        with self._physical():
            if self._monitor is None:
                from engine import dll
                self._monitor=_Monitor(dll,self.event,device,bounds)
                self.sampling=self._monitor.method
            return self._monitor.sample(device,bounds,size,self.read,overview=overview)

    def read(self, bounds, size):
        """Copy precisely the selected source rectangle, including negative origins."""
        ui = self.ui
        w, h = size
        with self._physical():
            screen = ui.checked(self.get_dc(None))
            dc = bitmap = old = None
            try:
                dc = ui.checked(ui.createDC(screen))
                # Top-down 32-bit BI_RGB. Scale at the source for Live's small repaint sample.
                header = (C.c_int * 11)(40, w, -h, 0x200001)
                bits = C.c_void_p()
                bitmap = ui.checked(ui.makeDib(dc, header, 0, C.byref(bits), None, 0))
                ui.checked(bits.value)
                old = ui.checked(ui.select(dc, bitmap))
                ui.checked(self.mode(dc, 4))  # HALFTONE
                ui.checked(self.origin(dc, 0, 0, None))
                ui.checked(self.stretch(dc, 0, 0, w, h, screen, *bounds, 0x40CC0020))  # SRCCOPY | CAPTUREBLT
                ui.checked(self.flush())
                return C.string_at(bits, w * h * 4)
            finally:
                if old:
                    ui.select(dc, old)
                if bitmap:
                    ui.release(bitmap)
                if dc:
                    ui.deleteDC(dc)
                self.release_dc(None, screen)

    def ocr(self, raw, size):
        # Use the system WinRT projection. No profile, shell lookup, window, temp
        # file or user string in the command. Image bytes travel only on stdin.
        directory = C.create_unicode_buffer(32768)
        if not 0 < self.ui.K.GetSystemDirectoryW(directory, len(directory)) < len(directory):
            raise OSError()
        exe = Path(directory.value) / "WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([str(exe), "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _OCR],
                                input=struct.pack("<ii", *size) + raw, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, timeout=6, check=True, creationflags=0x08000000,
                                cwd=str(exe.parent))
        if len(result.stdout) > 2_000_000:
            raise ValueError()
        rows = json.loads(result.stdout.decode("utf-8-sig"))
        return [(row["label"], row["edges"]) for row in rows]


_OCR = r"""
$ErrorActionPreference = 'Stop'
$env:PSModulePath = $PSHOME + '\Modules'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$engine = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { throw 'OCR unavailable' }
$reader = [IO.BinaryReader]::new([Console]::OpenStandardInput())
$width = $reader.ReadInt32()
$height = $reader.ReadInt32()
$writer = [Windows.Storage.Streams.DataWriter,Windows.Storage.Streams,ContentType=WindowsRuntime]::new()
$writer.WriteBytes($reader.ReadBytes(4 * $width * $height))
$bitmap = [Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::CreateCopyFromBuffer(
    $writer.DetachBuffer(), [Windows.Graphics.Imaging.BitmapPixelFormat,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::Bgra8,
    $width, $height, [Windows.Graphics.Imaging.BitmapAlphaMode,Windows.Graphics.Imaging,ContentType=WindowsRuntime]::Ignore)
$method = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Length -eq 1 -and $_.GetGenericArguments().Length -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq ('IAsyncOperation' + [char]96 + '1')
} | Select-Object -First 1
$task = $method.MakeGenericMethod([Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]).Invoke(
    $null, @($engine.RecognizeAsync($bitmap)))
$rows = @(foreach ($line in $task.GetAwaiter().GetResult().Lines) {
    $left = $width
    $top = $height
    $right = $bottom = 0
    foreach ($word in $line.Words) {
        $r = $word.BoundingRect
        $left = [Math]::Min([double]$left, [double]$r.X)
        $top = [Math]::Min([double]$top, [double]$r.Y)
        $right = [Math]::Max([double]$right, [double]($r.X + $r.Width))
        $bottom = [Math]::Max([double]$bottom, [double]($r.Y + $r.Height))
    }
    @{label = $line.Text; edges = @($left, $top, $right, $bottom)}
})
ConvertTo-Json -Compress -Depth 3 -InputObject $rows
"""
