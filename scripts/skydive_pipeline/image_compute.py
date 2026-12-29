"""Choose an exact edge filter without pausing input to initialize GPU drivers."""
from __future__ import annotations

from collections import deque
from contextlib import suppress
from dataclasses import dataclass, field
import queue
import sys
import threading
import time

from . import graphics
from .gpu_devices import LIMIT, NativeEdges, Unavailable, native_library


def _on_battery():
    if sys.platform=="win32":
        try:
            import ctypes as c
            # SYSTEM_POWER_STATUS is 4 bytes followed by two DWORDs.
            state = (c.c_uint32*3)()
            power = c.WinDLL("kernel32.dll",winmode=0x800).GetSystemPowerStatus
            power.argtypes,power.restype = [c.c_void_p],c.c_int
            if power(state):
                return (state[0]&255)==0 or (state[0]>>24)==1
        except (AttributeError,OSError):
            pass
    elif sys.platform=="linux":
        try:
            from pathlib import Path
            return any(p.read_text(encoding="ascii").strip()=="Discharging"
                       for p in Path("/sys/class/power_supply").glob("BAT*/status"))
        except (OSError,ValueError):
            pass
    return False


@dataclass
class _Job:
    width: int
    height: int
    pixels: bytes = field(repr=False)
    done: threading.Event = field(default_factory=threading.Event)
    result: bytes | None = field(default=None,repr=False)


class Router:
    """One bounded private queue. Only the worker touches its optional GPU context."""
    def __init__(self, mode=None):
        self.mode = graphics.mode() if mode is None else mode
        self.lock = threading.Lock()
        self.pending = queue.Queue(maxsize=1)
        self.stop = threading.Event()
        self.calls = deque(maxlen=6)
        self.cpu = threading.local()
        self.worker = None
        self.busy = False
        self.routes = (None,None)
        self.state = "cpu" if self.mode=="cpu" else "idle"
        self.last = "unused"

    def status(self):
        with self.lock:
            return dict(mode=self.mode,state=self.state,last=self.last,
                        medium=self.routes[0],large=self.routes[1])

    def _local(self):
        if not hasattr(self.cpu,"backend"):
            self.cpu.backend = self.cpu.dll = None
            try:
                dll = native_library()
                if dll is not None:
                    backend = NativeEdges(dll)
                    graphics.validate(backend)
                    self.cpu.backend,self.cpu.dll = backend,dll
            except Exception:
                self.cpu.backend = None
        return self.cpu.backend

    def _plan(self, size, dll):
        if self.stop.is_set() or self.state!="idle":
            return
        if self.mode=="auto":
            if size < graphics.MIN_PIXELS:
                return
            now = time.monotonic()
            self.calls.append(now)
            if len(self.calls)<self.calls.maxlen or now-self.calls[0]>8:
                return
            if _on_battery():
                self.calls.clear()
                return
        self.state = "checking"
        self.worker = threading.Thread(target=self._serve,args=(dll,),daemon=True,
                                       name="SkyUse local image compute")
        try:
            self.worker.start()
        except RuntimeError:
            self.worker = None
            self.state = "cpu"

    def _serve(self, dll):
        backend = None
        job = None
        state = "cpu"
        try:
            outcome = graphics.calibrate(dll,self.mode,quick=True,stop=self.stop)
            candidates = [outcome.entries[i][1] for i in outcome.winners]
            gpu = next((c for c in candidates if c.api not in graphics.CPU),None)
            if gpu is not None and not self.stop.is_set():
                backend = gpu.create()
                graphics.validate(backend)
            with self.lock:
                if self.stop.is_set():
                    return
                self.routes = tuple(c.api for c in candidates)
                if backend is None:
                    return
                self.state = "ready"
            while not self.stop.is_set():
                try:
                    job = self.pending.get(timeout=30.0)
                except queue.Empty:
                    state = "idle"
                    return
                if job is None or self.stop.is_set():
                    return
                try:
                    mask = backend.run(job.width,job.height,job.pixels)
                    if type(mask) is not bytes or len(mask)!=job.width*job.height:
                        raise Unavailable("invalid_compute_result")
                    if not self.stop.is_set():
                        job.result = mask
                    del mask
                finally:
                    job.pixels = b""
                    job.done.set()
                    job = None
        except Exception:
            state = "fallback"
        finally:
            if backend is not None:
                with suppress(Exception):
                    backend.close()
            with self.lock:
                self.worker = None
                if not self.stop.is_set():
                    self.state = state
                    if state!="cpu":
                        self.routes = (None,None)
                    self.calls.clear()
                if job is not None:
                    job.pixels = b""
                    job.done.set()
                while not self.pending.empty():
                    orphan = self.pending.get_nowait()
                    if orphan is not None:
                        orphan.pixels = b""
                        orphan.done.set()

    def _gpu(self,w,h,raw,route):
        with self.lock:
            if self.busy or self.state!="ready" or self.stop.is_set():
                return None
            job = _Job(w,h,raw)
            self.busy = True
            self.pending.put_nowait(job)
        try:
            if job.done.wait(.020) and not self.stop.is_set() and job.result is not None:
                self.last = route
                return job.result
            # Do not let a failed or stuck driver stall subsequent interaction.
            self.close()
            return None
        finally:
            with self.lock:
                self.busy = False

    def edges(self,image):
        from PIL import Image
        w,h = image.size
        pixels = w*h
        if (image.mode!="RGB" or min(w,h)<1 or max(w,h)>16384 or pixels>LIMIT
                or pixels<256):
            self.last = graphics.PORTABLE
            return graphics.reference(image)
        cpu = self._local()
        with self.lock:
            self._plan(pixels,self.cpu.dll)
            route = self.routes[int(pixels>=graphics.LARGE_PIXELS)]
            if pixels<graphics.MIN_PIXELS and self.mode=="auto":
                route = None
        raw = None
        if route and route not in graphics.CPU:
            raw = image.tobytes("raw","RGBX")
            mask = self._gpu(w,h,raw,route)
            if mask is not None:
                return Image.frombytes("L",(w,h),mask)
        if cpu is not None and route!=graphics.PORTABLE:
            try:
                if raw is None:
                    raw = image.tobytes("raw","RGBX")
                result = cpu.run(w,h,raw)
                self.last = graphics.NATIVE
                return Image.frombytes("L",(w,h),result)
            except Exception:
                self.cpu.backend = None
        self.last = graphics.PORTABLE
        return graphics.reference(image)

    def close(self):
        with self.lock:
            self.stop.set()
            self.state = "cpu"
            self.routes = (None,None)
            if self.worker and self.pending.empty():
                self.pending.put_nowait(None)


_shared = Router()
_shared_lock = threading.Lock()


def edges(image):
    return _shared.edges(image)


def layout_scanner():
    """Optional CPU box scan from the same verified image library."""
    router = _shared
    if router._local() is None:
        return None
    return getattr(router.cpu.dll,"sky_layout_boxes",None)


def status():
    return _shared.status()


def close():
    global _shared
    with _shared_lock:
        current,_shared = _shared,Router()
    current.close()
