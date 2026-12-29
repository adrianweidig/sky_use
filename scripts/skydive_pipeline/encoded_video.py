"""Opt-in local packets for a single already-authorized window capture.

Only the latest frame is sampled. No background reader, network, history,
clipboard or file output. Keep the stream in a with block on its owner thread.
"""
import ctypes as C
from dataclasses import dataclass, field
import math
import threading
import time

from .frames import RegionStream

_CODECS = {"h264": 1, "hevc": 2, "h264_baseline": 3, "jpeg": 4}
_PATHS = {"d3d": 1, "hardwareUpload": 2, "software": 3}
_PATH_NAMES = {v: k for k, v in _PATHS.items()}


def _integer(value, lo, hi):
    return type(value) is int and lo <= value <= hi


@dataclass(frozen=True)
class VideoOptions:
    codec: str = "h264"
    fps: int = 30
    bitrate: int = 4_000_000
    key_interval: int | None = None
    path: str = "d3d"
    jpeg_quality: int = 85

    def __post_init__(self):
        if (type(self.codec) is not str or self.codec not in _CODECS
                or type(self.path) is not str or self.path not in _PATHS
                or not _integer(self.fps, 1, 120)
                or not _integer(self.bitrate, 64_000, 100_000_000)
                or not _integer(self.jpeg_quality, 1, 95)
                or self.key_interval is not None and not _integer(self.key_interval, 1, 60*self.fps)):
            raise ValueError("invalid_video_settings")


@dataclass(frozen=True)
class VideoPacket:
    generation: int
    frame: int
    size: tuple[int, int]
    pts_100ns: int
    age_ms: float
    codec: str
    path: str
    keyframe: bool
    bitrate: int | None
    fallback_hresult: int | None
    data: bytes = field(repr=False)


class _Result(C.Structure):
    _fields_ = [("length", C.c_uint32), ("path", C.c_uint32), ("key", C.c_uint32),
                ("bitrate", C.c_uint32), ("failure", C.c_int32), ("reserved", C.c_uint32),
                ("pts", C.c_int64), ("age", C.c_double)]


def _validate(generation, region, size, options):
    x, y, w, h = region
    dw, dh = size
    minimum = 4 if options.codec == "jpeg" else 64
    if (not _integer(generation, 1, 2**32-1)
            or not all(_integer(v, 0, 2**31-1) for v in (x, y, w, h, dw, dh))
            or not (minimum <= dw <= min(8192, w) and minimum <= dh <= min(8192, h))
            or options.codec != "jpeg" and (dw % 2 or dh % 2) or dw*dh > 16_777_216):
        raise ValueError("invalid_video_crop")


def _bind(dll):
    u, i = C.c_uint32, C.c_int32
    start, read, stop = dll.sky_codec_open, dll.sky_codec_next, dll.sky_codec_close
    start.argtypes = [u, i, i, i, i, *([u]*7), C.POINTER(u)]
    start.restype = i
    read.argtypes = [u, u, u, u, u, C.c_void_p, u, C.POINTER(_Result)]
    read.restype = i
    stop.argtypes, stop.restype = [u, u], None
    return start, read, stop


class EncodedStream:
    """Bounded pull interface. Caller owns the returned immutable packet."""

    def __init__(self, dll, generation, region, size, options=None, *, check=None):
        options = VideoOptions() if options is None else options
        if type(options) is not VideoOptions:
            raise ValueError("invalid_video_settings")
        _validate(generation, region, size, options)
        self.generation, self.region, self.size = generation, tuple(region), tuple(size)
        self.options, self.check = options, check
        self.refresh, self.bitrate = True, options.bitrate
        self.frame = self.skipped = self.count = self.token = 0
        self.last_pts = -1
        self.owner = threading.get_ident()
        self.closed = False
        self._recording = None
        self.raw = self.ptr = None
        self.first = self.due = None
        if check:
            check()
        if options.codec == "jpeg":
            self.raw = RegionStream(dll, generation, self.region, self.size)
            return
        start, self.read, self.stop = _bind(dll)
        self.capacity = min(16 << 20, max(1 << 20, size[0]*size[1]*2+65_536))
        self.ptr = (C.c_ubyte*self.capacity)()
        token = C.c_uint32()
        status = start(generation, *self.region, *self.size, options.fps, options.bitrate,
                       options.key_interval or 2*options.fps, _CODECS[options.codec],
                       _PATHS[options.path], C.byref(token))
        if status != 1 or not token.value:
            self.close()
            raise RuntimeError(f"video_channel_unavailable (0x{status & 0xffffffff:08x})")
        self.token = token.value

    def _active(self):
        if self.closed or self.owner != threading.get_ident():
            raise RuntimeError("video_closed_or_different_thread")

    def __enter__(self):
        self._active()
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.closed:
            return
        self._active()
        self.closed = True
        try:
            if self._recording is not None:
                self._recording.close()
            if self.token:
                self.stop(self.generation, self.token)
        finally:
            self.token = 0
            if self.ptr is not None:
                C.memset(self.ptr, 0, self.capacity)
                self.ptr = None
            if self.raw is not None:
                if isinstance(getattr(self.raw, "pixels", None), bytearray):
                    self.raw.pixels[:] = bytes(len(self.raw.pixels))
                if hasattr(self.raw, "close"):
                    self.raw.close()
                self.raw = None

    def delivery(self, payload_type, *, mtu=1200):
        """Paced RTP output with optional, explicitly supplied receiver reports."""
        from .media_delivery import MediaDelivery
        return MediaDelivery(self,payload_type,mtu=mtu)

    def record(self, *, seconds=10, rotate=None, max_bytes=32<<20, audio_rate=None):
        """Attach one temporary window recording, disabled by default."""
        from .local_recording import RollingRecording
        self._active()
        if self._recording is not None:
            raise RuntimeError("recording_already_active")
        if self.check:
            self.check()
        self._recording = RollingRecording(self,seconds=seconds,rotate=rotate,
                                           max_bytes=max_bytes,audio_rate=audio_rate)
        return self._recording

    def request_keyframe(self):
        self._active()
        self.refresh = True

    def set_bitrate(self, bits_per_second):
        """Set a target. Each packet reports the rate actually accepted."""
        self._active()
        if self.options.codec == "jpeg" or not _integer(bits_per_second, 64_000, 100_000_000):
            raise ValueError("invalid_video_bitrate")
        self.bitrate = bits_per_second

    def _jpeg(self):
        from io import BytesIO
        from PIL import Image
        if self.due is not None and time.perf_counter() < self.due:
            return None
        pixels = self.raw.next()
        if pixels is None:
            return None
        started = time.perf_counter()
        stamp = started - self.raw.age_ms/1000
        if self.first is None:
            self.first = stamp
        self.due = started + 1/self.options.fps
        out = BytesIO()
        with Image.frombytes("RGB", self.size, pixels, "raw", "BGRX") as img:
            img.save(out, format="JPEG", quality=self.options.jpeg_quality)
        return VideoPacket(self.generation, self.raw.frame, self.size, round((stamp-self.first)*1e7),
                           (time.perf_counter()-stamp)*1000, "jpeg", "software", True, None, None,
                           out.getvalue())

    def _native(self):
        result = _Result()
        seq = self.read(self.generation, self.token, self.frame, int(self.refresh), self.bitrate,
                        self.ptr, self.capacity, C.byref(result))
        if not seq:
            return None
        if seq < 0:
            raise RuntimeError(f"video_interrupted (0x{seq & 0xffffffff:08x})")
        if (not 0 < result.length <= self.capacity or result.path not in _PATH_NAMES
                or result.key not in (0, 1) or result.reserved
                or not 64_000 <= result.bitrate <= 100_000_000
                or self.refresh and not result.key):
            raise RuntimeError("invalid_packet_metadata")
        data = C.string_at(self.ptr, result.length)
        C.memset(self.ptr, 0, result.length)
        if not data.startswith(b"\0\0\0\1"):
            raise RuntimeError("missing_annex_b_prefix")
        return VideoPacket(self.generation, seq, self.size, result.pts, result.age,
                           self.options.codec, _PATH_NAMES[result.path], bool(result.key),
                           result.bitrate, result.failure & 0xffffffff or None, data)

    def next(self):
        self._active()
        try:
            if self.check:
                self.check()
            packet = self._jpeg() if self.raw is not None else self._native()
            if self.check:
                self.check()
            if packet is None:
                return None
            if (packet.frame <= self.frame or packet.pts_100ns <= self.last_pts
                    or not self.frame and packet.pts_100ns != 0
                    or not math.isfinite(packet.age_ms) or packet.age_ms < 0):
                raise RuntimeError("video_source_changed")
            if self.frame:
                self.skipped += packet.frame - self.frame - 1
            self.frame, self.last_pts = packet.frame, packet.pts_100ns
            self.count += 1
            self.refresh = False
            if self._recording is not None:
                self._recording._append(packet)
            return packet
        except BaseException:
            self.close()
            raise
