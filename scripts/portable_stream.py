"""Bounded window stream. Capture callbacks replace a single immutable frame."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from threading import Condition, Event
from time import perf_counter as clock
from PIL import Image


@dataclass(frozen=True)
class Window:
    xid: int
    pid: int
    app: str
    title: str
    bounds: tuple[int, int, int, int]

    @property
    def token(self):
        return f"{self.xid}.{self.pid}"


def region_for(rect, dimensions, minimum=8):
    width, height = dimensions
    if rect is None:
        rect = (0, 0, width, height)
    if (not isinstance(rect, (tuple, list)) or len(rect) != 4
            or any(type(v) is not int or v < 0 for v in rect)
            or min(rect[2:]) < minimum or rect[2] * rect[3] > 36_000_000
            or rect[0] + rect[2] > width or rect[1] + rect[3] > height):
        raise ValueError("Ausschnitt außerhalb des Zielfensters.")
    return tuple(rect)


@dataclass(frozen=True)
class Frame:
    frame: int
    at: float
    size: tuple[int, int]
    pixels: bytes

    def crop(self, region=None, size=None):
        x, y, w, h = region_for(region, self.size, minimum=4)
        # Decode only the requested rectangle, even for an 8K source.
        stride = self.size[0] * 4
        start = y * stride + x * 4
        view = memoryview(self.pixels)[start:start + (h - 1) * stride + w * 4]
        image = Image.frombytes("RGB", (w, h), view, "raw", "BGRX", stride, 1)
        if size is not None and (w, h) != tuple(size):
            image = image.resize(size, Image.Resampling.BILINEAR)
        return image

    def sample(self, region, size):
        """Only for repaint cues. Select a sparse grid inside the requested rectangle."""
        x, y, w, h = region_for(region, self.size, minimum=4)
        region_for((0, 0, *size), (w, h), minimum=4)
        # A read-only view over the immutable buffer. With nearest-neighbour
        # sampling RGBA is just a 4-byte stride, preserving BGRX byte order.
        mapped = Image.frombuffer("RGBA", self.size, self.pixels, "raw", "RGBA", 0, 1)
        return mapped.resize(size, Image.Resampling.NEAREST, box=(x, y, x+w, y+h)).tobytes()


class Feed:
    """One generation per capture subscription. Old views cannot follow focus."""
    def __init__(self, generation, size):
        self.generation, self.size = generation, tuple(size)
        region_for(None, self.size)
        self.lock = Condition()
        self.closed = Event()
        self.reason = ""
        self.latest = None
        self.seq = 0

    def close(self, reason="Stream beendet."):
        with self.lock:
            if not self.closed.is_set():
                self.reason = reason
            self.closed.set()
            self.latest = None
            self.lock.notify_all()

    def push(self, pixels, at=None):
        if len(pixels) != self.size[0] * self.size[1] * 4:
            self.close("Fenstergröße oder Pixelformat geändert. Neu prüfen.")
            return
        captured = clock() if at is None else at
        if not isfinite(captured) or captured > clock():
            raise ValueError("Ungültige Aufnahmezeit.")
        with self.lock:
            if self.closed.is_set() or self.latest and self.latest.at > captured:
                return
            self.seq += 1
            self.latest = Frame(self.seq, captured, self.size, bytes(pixels))
            self.lock.notify_all()

    def read(self, after=0, timeout=1):
        with self.lock:
            self.lock.wait_for(lambda: self.closed.is_set() or self.seq > after, timeout)
            if self.closed.is_set():
                raise RuntimeError(self.reason)
            return self.latest if self.seq > after else None

    def sky_watch(self, _):
        return self.closed.is_set()

    def sky_stream_view(self, generation, region, size):
        if generation != self.generation:
            raise RuntimeError("Veraltete Aufnahme.")
        return View(self, region, size)


class View:
    def __init__(self, feed, region, size):
        self.feed, self.generation = feed, feed.generation
        self.region = region_for(region, feed.size, minimum=4)
        self.size = tuple(size) if size is not None else self.region[2:]
        region_for((0, 0, *self.size), self.region[2:], minimum=4)
        self.frame = self.count = self.skipped = 0
        self.age_ms = 0.
        self.pixels = bytearray()
        self.repaint_only = False

    def next(self):
        item = self.feed.read(self.frame, timeout=.012)
        if item is None:
            return None
        if self.repaint_only:
            pixels = item.sample(self.region, self.size)
        else:
            image = item.crop(self.region, self.size)
            pixels = bytearray(image.convert("RGBA").tobytes("raw", "BGRA"))
        with self.feed.lock:
            if self.feed.closed.is_set():
                raise RuntimeError(self.feed.reason)
            self.pixels = pixels
            self.age_ms = 1000 * (clock() - item.at)
            if self.frame:
                self.skipped += max(0, item.frame - self.frame - 1)
            self.frame = item.frame
            self.count += 1
            return self.pixels
