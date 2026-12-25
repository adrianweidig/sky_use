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
        if self.event:
            self.ui.closeSlot(self.event)
            self.event = None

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
