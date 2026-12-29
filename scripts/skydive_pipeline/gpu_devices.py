"""Private compute devices. No monitor, capture object or user settings."""
from __future__ import annotations

import ctypes as C
from dataclasses import dataclass, field
import sys
import threading
from typing import Callable

LIMIT = 1280 * 900
VENDORS = {0x10DE: "NVIDIA", 0x1002: "AMD", 0x1022: "AMD", 0x8086: "Intel",
           0x5143: "Qualcomm", 0x13B5: "Arm", 0x106B: "Apple", 0x1010: "Imagination"}
MODES = ("auto", "cpu", "d3d12", "vulkan", "cuda", "metal")


class Unavailable(RuntimeError):
    """Fixed diagnostic codes only. Do not copy driver messages to clients."""


def model_name(value):
    return " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())[:128] or "GPU"


@dataclass(frozen=True)
class Device:
    name: str
    vendor: int
    # This transient binding is used only for matching APIs on the same host.
    luid: bytes | None = field(default=None, repr=False)
    dedicated_mib: int | None = None

    def summary(self):
        item = {"vendor": VENDORS.get(self.vendor, "Other"), "name": model_name(self.name)}
        if self.dedicated_mib:
            item["dedicated_mib"] = self.dedicated_mib
        return item


@dataclass(frozen=True)
class Candidate:
    api: str
    device: Device | None
    create: Callable = field(repr=False, compare=False)
    version: str = ""


class Backend:
    def __init__(self):
        self._owner = threading.get_ident()
        self._closed = False

    def check(self, w, h, source):
        if self._closed or self._owner != threading.get_ident():
            raise Unavailable("invalid_owner")
        if (type(w) is not int or type(h) is not int or not 1 <= min(w,h) <= max(w,h) <= 16384
                or w*h > LIMIT or type(source) is not bytes or len(source) != w*h*4):
            raise ValueError("invalid_edge_buffer")

    def close(self):
        if threading.get_ident() != self._owner:
            raise Unavailable("invalid_owner")
        self._closed = True


def library(windows, linux):
    if C.sizeof(C.c_void_p) != 8 or sys.byteorder != "little":
        raise Unavailable("unsupported_abi")
    if sys.platform == "win32":
        return C.WinDLL(windows, winmode=0x800)
    if sys.platform == "linux":
        return C.CDLL(linux)
    raise Unavailable("unsupported_platform")


class _Adapter(C.Structure):
    _fields_ = [(name,C.c_uint32) for name in ("vendor","device","low","high","flags","memory")] + [
        ("model",C.c_wchar*128)]


def _entry(dll, name, result, *args):
    method = getattr(dll, name)
    method.argtypes, method.restype = args, result
    return method


class NativeEdges(Backend):
    def __init__(self, dll, device=None):
        super().__init__()
        u, p, i = C.c_uint32, C.c_void_p, C.c_int32
        self._apply = _entry(dll,"sky_edges_apply",i,u,u,u,p,u,p,u)
        self._stop = None
        if device is not None:
            start = _entry(dll,"sky_edges_open",i,u,u)
            stop = _entry(dll,"sky_edges_close",None)
            if not device.luid or len(device.luid) != 8:
                raise Unavailable("unmatched_device")
            if start(*[int.from_bytes(device.luid[i:i+4],"little") for i in (0,4)]):
                raise Unavailable("d3d12_open")
            self._stop = stop

    def run(self, w, h, pixels):
        self.check(w,h,pixels)
        out = (C.c_ubyte*(w*h))()
        if self._apply(int(self._stop is not None),w,h,pixels,len(pixels),out,w*h):
            raise Unavailable("compute_error")
        return bytes(out)

    def close(self):
        super().close()
        if self._stop:
            self._stop()
            self._stop = None


def native_library():
    from .motion import library as stream_library
    if sys.platform not in ("win32","darwin","linux"):
        return None
    try:
        dll = stream_library("stream-31.dll" if sys.platform=="win32" else "features.dll")
        if getattr(dll,"sky_edges_apply",None):
            return dll
    except (AttributeError, OSError):
        pass
    return None


def dxgi(dll):
    if dll is None or sys.platform != "win32":
        return []
    info = _entry(dll,"sky_gpu_info",C.c_int32,C.c_uint32,C.POINTER(_Adapter),C.c_uint32)
    rows = []
    for index in range(32):
        adapter = _Adapter()
        state = info(index,C.byref(adapter),C.sizeof(adapter))
        if state == 1:
            break
        if state != 0:
            raise Unavailable("dxgi_query")
        if not adapter.flags & 1:
            continue
        luid = adapter.low.to_bytes(4,"little") + adapter.high.to_bytes(4,"little")
        device = Device(model_name(adapter.model),adapter.vendor,luid,adapter.memory or None)
        candidate = None
        if adapter.flags & 2:
            candidate = Candidate("d3d12",device,lambda gpu=device: NativeEdges(dll,gpu))
        rows.append((device,candidate))
    return rows
