"""Opt-in rolling recording of a single, already scoped local video channel.

Input is SkyUse's own low-delay, 8-bit 4:2:0 profile or JPEG. No display,
microphone, files, subprocesses or network operations are used here.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import struct
import threading

from .encoded_video import VideoPacket
from .media_audio import AudioBlock

_SECOND = 10_000_000
_START = b"\x00\x00\x00\x01"
_CODECS = {"jpeg": b"V_MJPEG", "h264": b"V_MPEG4/ISO/AVC",
           "h264_baseline": b"V_MPEG4/ISO/AVC", "hevc": b"V_MPEGH/ISO/HEVC"}


def _check(ok, reason="invalid_recording"):
    if not ok:
        raise ValueError(reason)


def _uint(n):
    return n.to_bytes(max(1, (n.bit_length()+7)//8), "big")


def _element(key, value):
    data = _uint(value) if type(value) is int else value
    n = len(data)
    width = max(1, ((n+1).bit_length()+6)//7)
    return _uint(key) + (n | 1 << (7*width)).to_bytes(width, "big") + data


def _units(data):
    _check(data.startswith(_START), "invalid_annex_b")
    pos = 4
    for _ in range(4096):
        end = data.find(_START, pos)
        unit = data[pos:] if end < 0 else data[pos:end]
        _check(len(unit) >= 2 and not unit[0] & 128, "invalid_nal")
        yield unit
        if end < 0:
            return
        pos = end+4
    raise ValueError("too_many_units")


def _parameter(unit):
    _check(1 < len(unit) <= 65535, "invalid_parameters")
    return struct.pack(">H",len(unit))+unit


def _config(first):
    """Build avcC/hvcC for the fixed SkyUse output profiles, one set per kind."""
    if first.codec == "jpeg":
        return b""
    hevc = first.codec == "hevc"
    required = (32,33,34) if hevc else (7,8)
    sets = {}
    for unit in _units(first.data):
        kind = (unit[0]>>1)&63 if hevc else unit[0]&31
        if kind in required:
            _check(kind not in sets or sets[kind] == unit, "mixed_parameters")
            sets[kind] = unit
    _check(len(sets) == len(required), "missing_parameters")
    if not hevc:
        sps,pps = sets[7],sets[8]
        _check(len(sps) >= 4 and sps[1] in (66,77,100), "unexpected_avc_profile")
        extra = b"\xfd\xf8\xf8\x00" if sps[1] == 100 else b""
        return b"\x01" + sps[1:4] + b"\xff\xe1" + _parameter(sps) + b"\x01" + _parameter(pps) + extra
    # The unescaped SPS begins with a 4-bit VPS id, 3-bit layer count
    # minus one and nesting flag, then 12 bytes of general profile/tier/level.
    sps = sets[33][2:].replace(b"\0\0\3",b"\0\0")
    _check(len(sps) >= 13 and (sps[1]&31) == 1, "unexpected_hevc_profile")
    layers = 1+((sps[0]>>1)&7)
    _check(layers <= 7)
    packing = layers<<3 | (sps[0]&1)<<2 | 3
    return (b"\x01"+sps[1:13]+b"\xf0\x00\xfc\xfd\xf8\xf8\x00\x00"+bytes((packing,3))
            + b"".join(bytes((128|k,0,1))+_parameter(sets[k]) for k in required))


def _track(video, fps, rate):
    e = _element
    w,h = video.size
    cfg = _config(video)
    v = (e(0xD7,1)+e(0x73C5,1)+e(0x83,1)+e(0x9C,0)+e(0x86,_CODECS[video.codec])
         + e(0x23E383,round(1e9/fps))+e(0xE0,e(0xB0,w)+e(0xBA,h)))
    if cfg:
        v += e(0x63A2,cfg)
    tracks = e(0xAE,v)
    if rate:
        audio = e(0xB5,struct.pack(">d",rate))+e(0x9F,1)+e(0x6264,16)
        tracks += e(0xAE,e(0xD7,2)+e(0x73C5,2)+e(0x83,2)+e(0x9C,0)
                    +e(0x86,b"A_PCM/INT/LIT")+e(0xE1,audio))
    return e(0x1654AE6B,tracks)


def _picture(packet):
    if packet.codec == "jpeg":
        _check(packet.data.startswith(b"\xff\xd8") and packet.data.endswith(b"\xff\xd9"),"invalid_jpeg")
        return packet.data
    return b"".join(struct.pack(">I",len(unit))+unit for unit in _units(packet.data))


@dataclass(frozen=True)
class LocalClip:
    fps: int
    frames: tuple[VideoPacket,...] = field(repr=False)
    audio: tuple[AudioBlock,...] = field(repr=False)

    def review(self):
        """Create a video index. Decoding is a separate, explicit owner action."""
        from .clip_review import ClipReview
        return ClipReview(self)

    def matroska(self):
        """Return a seekable MKV in memory. Timestamps use 100 microsecond ticks."""
        e = _element
        head = e(0x1A45DFA3,e(0x4286,1)+e(0x42F7,1)+e(0x42F2,4)+e(0x42F3,8)
                 +e(0x4282,b"matroska")+e(0x4287,4)+e(0x4285,2))
        first = self.frames[0]
        origin = first.pts_100ns
        rate = self.audio[0].rate if self.audio else None
        tracks = _track(first,self.fps,rate)
        rows = [((f.pts_100ns-origin+500)//1000,1,f) for f in self.frames]
        duration = rows[-1][0]+10_000/self.fps
        for a in self.audio:
            tick = max(0,(a.sample*_SECOND//rate-origin+500)//1000)
            rows.append((tick,2,a))
            duration = max(duration,tick+len(a.data)*5000/rate)
        rows.sort(key=lambda row:row[:2])
        info = e(0x1549A966,e(0x2AD7B1,100_000)+e(0x4489,struct.pack(">d",duration))
                 +e(0x4D80,b"SkyUse")+e(0x5741,b"SkyUse"))
        segment = bytearray(info+tracks)
        cues = bytearray()
        cluster = bytearray()
        base = 0
        for tick,track,item in rows:
            key = track==1 and item.keyframe
            if key or tick-base > 30_000:
                if cluster:
                    segment.extend(e(0x1F43B675,cluster))
                base = tick
                cluster = bytearray(e(0xE7,base))
                if key:
                    cues.extend(e(0xBB,e(0xB3,tick)+e(0xB7,e(0xF7,1)+e(0xF1,len(segment)))))
            block = struct.pack(">BhB",128|track,tick-base,128 if key or track==2 else 0)
            cluster.extend(e(0xA3,block+(_picture(item) if track==1 else item.data)))
        segment.extend(e(0x1F43B675,cluster))
        segment.extend(e(0x1C53BB6B,cues))
        return head+e(0x18538067,segment)


class RollingRecording:
    """Bounded keyframe-aligned trailing capture. The owner chooses retention.

    A completed rotation is available until the next one or take_part().
    Neither capture nor recording can be started by an incoming command.
    """

    def __init__(self, stream, *, seconds=10, rotate=None, max_bytes=32<<20, audio_rate=None):
        _check(type(seconds) is int and 1<=seconds<=120 and type(max_bytes) is int
               and 65_536<=max_bytes<=128<<20, "invalid_retention")
        _check(rotate is None or type(rotate) is int and 1<=rotate<=seconds,"invalid_rotation")
        _check(audio_rate is None or type(audio_rate) is int and audio_rate in
               (8000,12000,16000,22050,24000,32000,44100,48000),"invalid_audio_rate")
        self.stream = stream
        self.owner = threading.get_ident()
        self.rate = audio_rate
        self.limit = max_bytes
        self.seconds = seconds*_SECOND
        self.rotate = rotate*_SECOND if rotate else None
        self.frames, self.audio = deque(), deque()
        self._part = self._start = self._last_key = None
        self._next_audio = self.retained = self.dropped = 0
        self.closed = False
        self.waiting = True
        stream.request_keyframe()

    def _active(self):
        _check(not self.closed and self.owner==threading.get_ident(), "recording_closed")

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
        self.frames.clear()
        self.audio.clear()
        self._part = None
        self.retained = 0
        if self.stream._recording is self:
            self.stream._recording = None

    def add_audio(self, block):
        """Submit an explicitly supplied 20 ms mix on the channel's own timeline."""
        self._active()
        _check(self.rate and type(block) is AudioBlock and block.rate==self.rate
               and type(block.sample) is int and self._next_audio<=block.sample<2**60
               and type(block.data) is bytes and len(block.data)==self.rate//25,"invalid_audio_block")
        _check(self.frames and abs(block.sample*_SECOND//self.rate-self.frames[-1].pts_100ns)<=_SECOND,
               "audio_out_of_sync")
        _check(self.retained+len(block.data)<=self.limit,"recording_full")
        self.audio.append(block)
        self.retained += len(block.data)
        self._next_audio = block.sample+len(block.data)//2

    def _select(self, start, end):
        frames = tuple(v for v in self.frames if start<=v.pts_100ns<end)
        _check(frames and frames[0].keyframe,"no_start_frame")
        # Slice boundary blocks at the exact sample instead of leaking audio
        # from the previous crop or emitting the same sample in two parts.
        audio = []
        if self.rate:
            lo,hi = ((n*self.rate+_SECOND-1)//_SECOND for n in (start,end))
            for block in self.audio:
                a = max(lo,block.sample)
                b = min(hi,block.sample+len(block.data)//2)
                if a<b:
                    audio.append(AudioBlock(a,self.rate,block.data[2*(a-block.sample):2*(b-block.sample)]))
        return LocalClip(self.stream.options.fps,frames,tuple(audio))

    def tail(self):
        self._active()
        _check(self.frames,"no_start_frame")
        return self._select(self.frames[0].pts_100ns,
                            self.frames[-1].pts_100ns+round(_SECOND/self.stream.options.fps))

    def take_part(self):
        self._active()
        part,self._part = self._part,None
        return part

    def _append(self, packet):
        self._active()
        _check(packet.generation==self.stream.generation and packet.codec==self.stream.options.codec
               and packet.size==self.stream.size and packet.codec in _CODECS, "changed_stream")
        now = packet.pts_100ns
        if self.frames:
            _check(now>self.frames[-1].pts_100ns and packet.frame>self.frames[-1].frame,"invalid_order")
        if not self.frames:
            _check(packet.keyframe,"no_start_frame")
            self._start = now
        if packet.keyframe:
            self.waiting = False
            self._last_key = now
            if self.rotate and now-self._start>=self.rotate:
                if self._part is not None:
                    self.dropped += 1
                self._part = self._select(self._start,now)
                self._start = now
        self.frames.append(packet)
        self.retained += len(packet.data)
        while self.frames and (self.retained>self.limit or now-self.frames[0].pts_100ns>self.seconds
                               or len(self.frames)>14_400):
            self.retained -= len(self.frames.popleft().data)
            while self.frames and not self.frames[0].keyframe:
                self.retained -= len(self.frames.popleft().data)
            while self.audio and (not self.frames or
                    (self.audio[0].sample+len(self.audio[0].data)//2)*_SECOND<=self.frames[0].pts_100ns*self.rate):
                self.retained -= len(self.audio.popleft().data)
            if self.frames and self._start<self.frames[0].pts_100ns:
                if self.rotate:
                    self.dropped += 1
                self._start = self.frames[0].pts_100ns
        if not self.frames:
            self.dropped += 1
        ahead = now+round(_SECOND/self.stream.options.fps)
        cadence = self.seconds//2
        if self.retained>self.limit*3//4:
            cadence = min(cadence,_SECOND//2)
        if (not self.frames or self.rotate and ahead-self._start>=self.rotate
                or ahead-self._last_key>=cadence):
            if not self.waiting:
                self.stream.request_keyframe()
                self.waiting = True
