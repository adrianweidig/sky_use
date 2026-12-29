"""Opt-in screen observation for Live. No input lease, focus, window lookup or recordings."""
from __future__ import annotations

import base64
from hashlib import blake2s
from io import BytesIO
import re
from secrets import token_hex
import sys
import threading
from time import perf_counter as clock

from PIL import Image

from .anchors import normalized
from .session_access import READ_ONLY, report
from .session_end import End


def _backend():
    if sys.platform != "win32":
        raise RuntimeError("screen_unavailable")
    from .desktop_source_windows import Windows
    return Windows()


def _choices(displays):
    """Opaque identities include the entire arrangement, even for one selected display."""
    ordered = sorted(displays, key=lambda d: (not d[1], d[2], d[0]))
    if (not ordered or len({d[0] for d in ordered}) != len(ordered)
            or sum(d[1] for d in ordered) != 1):
        return []
    rects = []
    for _, _, (x, y, w, h) in ordered:
        if any(type(n) is not int for n in (x, y, w, h)) or min(w, h) < 8:
            return []
        if any(x < r and l < x+w and y < b and t < y+h for l, t, r, b in rects):
            return []  # overlapping or mirrored outputs aren't separate capture scopes
        rects.append((x, y, x + w, y + h))

    left, top = min(r[0] for r in rects), min(r[1] for r in rects)
    width, height = max(r[2] for r in rects) - left, max(r[3] for r in rects) - top
    sources = []
    for i, (device, primary, bounds) in enumerate([("", False, (left, top, width, height)), *ordered]):
        w, h = bounds[2:]
        if w * h > 36_000_000 or max(w, h) > 32767:
            continue
        kind = "monitor" if i else "desktop"
        match = re.search(r"DISPLAY([1-9][0-9]*)$", str(device))
        index = int(match[1]) if match else i
        key = blake2s(repr((ordered, i)).encode(), digest_size=8).hexdigest()
        source = f"{kind}-{key}"
        sources.append(dict(id=source, window=source, kind=kind, index=index, primary=primary,
                            app=f"Monitor {index}" if i else "Desktop", bounds=list(bounds),
                            indicator_bounds=list(bounds if i else ordered[0][2])))
    return sources


def list_sources():
    """Only enumerate geometry. Never read pixels, titles or application identities here."""
    try:
        return _choices(_backend().monitors())
    except (AttributeError, ImportError, OSError, RuntimeError, TypeError, ValueError):
        return []


def _fit(width, height, limit):
    scale = min(1., limit / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


class _View:
    """Pull a single bounded BGRX sample on demand. No capture backlog or image cache."""
    def __init__(self, desktop, size):
        self.desktop = desktop
        self.generation = desktop.generation
        self.size = size
        self.pixels = None
        self.frame = self.count = self.skipped = 0
        self.age_ms = self.due = 0.

    def next(self):
        delay = self.due - clock()
        if delay > 0:
            self.desktop.closed.wait(min(delay, .012))
            self.desktop.check()
            if clock() < self.due:
                return None
        self.due = clock() + 1 / self.desktop.fps
        self.frame, self.pixels, self.age_ms = self.desktop._read(self.size)
        self.count += 1
        return self.pixels


class DesktopSource:
    """A single explicit display selection. A stopped object cannot be reused."""
    is_screen = True

    def __init__(self, source, *, share_screen=False, fps=8):
        if (share_screen is not True or not isinstance(source, str)
                or not re.fullmatch(r"(?:desktop|monitor)-[0-9a-f]{16}", source)
                or type(fps) is not int or not 1 <= fps <= 30):
            raise ValueError("screen_consent_required")
        self.backend = _backend()
        layout = list(self.backend.monitors())
        self._target = next((s for s in _choices(layout) if s["id"] == source), None)
        if self._target is None:
            raise RuntimeError("screen_changed")
        self.source, self.fps = source, fps
        self._bounds = tuple(self._target["bounds"])
        self._device = (next(d[0] for d in layout if tuple(d[2])==self._bounds)
                        if self._target["kind"]=="monitor" else None)
        self._region = (0, 0, *self._bounds[2:])
        self.closed = threading.Event()
        self._io = threading.RLock()
        self._indicator = self._watchdog = self.token = self.end_reason = None
        self.generation = 1
        self._frame = 0
        self.dll = self  # RegionStream protocol and session-local Inbox.stop signal

    @property
    def target(self):
        return dict(self._target, bounds=list(self._bounds), indicator_bounds=self._target["indicator_bounds"][:])

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def bind_indicator(self, visible):
        if self._indicator is not None or not callable(visible) or self.closed.is_set():
            raise ValueError("indicator_required")
        self._indicator = visible

    def _stop(self, reason):
        if not self.closed.is_set():
            self.end_reason = reason
            self.closed.set()

    def close(self, reason=None):
        """A non-owner thread can interrupt the feed but never signal other readers."""
        self._stop(End.MANUAL)
        if reason is None:
            if self._watchdog and self._watchdog.is_alive():
                self._watchdog.join()
            with self._io:
                if self.token:
                    self.token = None
                    self.backend.close()
                self._indicator = None

    def _watch(self):
        try:
            while not self.closed.wait(.008):
                if self.backend.cancelled():
                    self._stop(End.MANUAL)
        except Exception:
            self._stop(End.DESKTOP)

    def check(self):
        with self._io:
            if self.token is None or self.closed.is_set():
                raise RuntimeError("screen_stopped")
            try:
                if self.backend.cancelled():
                    self._stop(End.MANUAL)
                elif not self._indicator():
                    self._stop(End.INDICATOR)
                elif not self.backend.active():
                    self._stop(End.DESKTOP)
                elif self._target not in _choices(self.backend.monitors()):
                    self._stop(End.CAPTURE)
            except Exception:
                self._stop(End.DESKTOP)
            if self.closed.is_set():
                raise RuntimeError("screen_stopped")

    def sky_watch(self, _):
        return self.closed.is_set()

    def foreground(self):
        # The watcher's presence comparison uses an opaque source ID, never a HWND.
        return self.source if self.token and not self.closed.is_set() else None

    def _state(self):
        self.check()
        sampling=getattr(self.backend,"sampling",None)
        details={"sampling":sampling} if type(sampling) is str and sampling in ("dxgi","gdi") and self._frame else {}
        return report(dict(window=self.source, app=self._target["app"], bounds=list(self._bounds),
                           generation=self.generation, frames=self._frame, foreground=True,
                           is_screen=True, kind=self._target["kind"],**details), "observe")

    def _require_region(self, region):
        if (not isinstance(region, (list, tuple)) or any(type(n) is not int for n in region)
                or tuple(region) != self._region):
            raise ValueError("screen_region_changed")

    def sky_stream_view(self, generation, region, size):
        if type(generation) is not int or generation != self.generation:
            raise ValueError("screen_changed")
        return self.frames(region, size)

    def frames(self, region, size=None):
        self._require_region(region)
        size = self._region[2:] if size is None else tuple(size)
        if len(size) != 2 or any(type(v) is not int or not 4 <= v <= cap
                                 for v, cap in zip(size, self._region[2:])):
            raise ValueError("screen_size")
        self.check()
        return _View(self, size)

    def _read(self, size, *, overview=False):
        with self._io:
            self.check()
            at = clock()
            try:
                if self._device is not None and callable(getattr(type(self.backend),"read_monitor",None)):
                    read = self.backend.read_monitor
                    if overview and callable(getattr(type(self.backend),"overview_monitor",None)):
                        read = self.backend.overview_monitor
                    pixels = read(self._device,self._bounds,size)
                else:
                    pixels = self.backend.read(self._bounds, size)
                if len(pixels) != size[0] * size[1] * 4:
                    raise ValueError()
            except Exception:
                self._stop(End.CAPTURE)
                raise RuntimeError("screen_capture_failed") from None
            self.check()  # discard a read overlapping a display change, manual stop or lock
            self._frame += 1
            return self._frame, pixels, (clock() - at) * 1000

    def overview(self, *, active=0, size=(1024,640), rotations=None):
        """One local read-only layout within this source's existing display consent."""
        from .display_overview import compose
        with self._io:
            self.check()
            if self._target["kind"]=="monitor":
                displays=[self._bounds]
            else:
                layout=_choices(self.backend.monitors())
                if self._target not in layout:
                    self._stop(End.CAPTURE)
                    raise RuntimeError("screen_changed")
                displays=[s["bounds"] for s in layout if s["kind"]=="monitor"]
            if type(active) is not int or not 0<=active<len(displays):
                raise ValueError("invalid_display_selection")
            source_size=_fit(*self._bounds[2:],2048)
            number,raw,_=self._read(source_size,overview=True)
            result=compose(raw,source_size,self._bounds,displays,frame=number,generation=self.generation,
                           size=size,active=active,rotations=rotations)
            self.check()
            return result

    def _preview(self):
        size = _fit(*self._region[2:], 1024)
        number, raw, _ = self._read(size)
        buf = BytesIO()
        Image.frombytes("RGB", size, raw, "raw", "BGRX").save(buf, "JPEG", quality=86)
        data = buf.getvalue()
        if len(data) > 1_350_000:
            raise RuntimeError("preview_too_large")
        # A Guide frame identifier only. Never register a Preview or input anchor.
        view = dict(frame=number, width=size[0], height=size[1], region=list(self._region),
                    mimeType="image/jpeg", anchor=token_hex(8))
        return dict(stream=self._state(), frame=number, preview=view,
                    _preview_jpeg=base64.b64encode(data).decode("ascii"))

    def _inspect(self, match):
        if not isinstance(match, str) or len(match) > 120:
            raise ValueError("invalid_label")
        size = _fit(*self._region[2:], 4096)
        number, raw, _ = self._read(size)
        try:
            rows = self.backend.ocr(raw, size)
        except Exception:
            return dict(stream=self._state(), source="ocr", error="ocr_unavailable")
        text = normalized(match)
        targets = []
        for label, box in rows:
            if text and normalized(label) != text:
                continue
            l, t, r, b = [round(v * extent / cap) for v, extent, cap in
                          zip(box, self._region[2:] * 2, size * 2)]
            if 0 <= l < r <= self._region[2] and 0 <= t < b <= self._region[3]:
                targets.append(dict(label=label, role="text", box=[l, t, r-l, b-t]))
        return dict(stream=self._state(), frame=number, source="ocr", count=len(targets),
                    targets=targets[:16], truncated=len(targets) > 16)

    def invoke(self, name, **args):
        if name == "skyuse_start":
            if (self.token or self.closed.is_set() or not self._indicator
                    or args.keys() - {"window", "goal", "activate", "access"}
                    or args.get("window") != self.source or args.get("activate", False) is not False
                    or args.get("access", "observe") != "observe"):
                raise ValueError(READ_ONLY)
            self.backend.reserve()
            self.token = token_hex(12)
            try:
                state = self._state()
                self._watchdog = threading.Thread(target=self._watch, daemon=True, name="SkyUse screen stop")
                self._watchdog.start()
            except BaseException:
                self.close()
                raise
            return report(dict(session=self.token, stream=state), "observe")
        if not self.token or args.pop("session", None) != self.token:
            raise ValueError("screen_session")
        if name == "skyuse_stop" and not args:
            self.close()
            return dict(stopped=True)
        if name == "skyuse_status" and not args:
            return self._state()
        if (name == "skyuse_observe" and args.get("preview") is True
                and not args.keys() - {"preview", "region", "timeout_ms"}):
            self._require_region(args.get("region"))
            return report(self._preview(), "observe")
        if (name == "skyuse_inspect" and args.get("ocr") is True
                and not args.keys() - {"ocr", "region", "match"}):
            self._require_region(args.get("region"))
            return report(self._inspect(args.get("match", "")), "observe")
        raise ValueError(READ_ONLY)
