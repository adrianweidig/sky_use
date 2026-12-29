"""Local RTP payload adapter for an authorized host's own media stack.

Single NAL units and non-interleaved fragmentation, no DONL, CSRCs, padding,
header extensions or network I/O. This is a pre-transport buffer API.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import secrets
import struct

from .encoded_video import VideoPacket
from .media_audio import OpusClip

_HEADER = struct.Struct("!BBHII")
_START = b"\x00\x00\x00\x01"
_VIDEO = ("h264", "h264_baseline", "hevc")
_LIMIT = 16*1024*1024


def _check(ok, message="invalid_media_packet"):
    if not ok:
        raise ValueError(message)


def _uint(v,bits):
    return type(v) is int and 0<=v<1<<bits


def _fragments(unit, hevc, limit):
    _check(len(unit)>(1 if hevc else 0) and not unit[0]&128)
    kind=(unit[0]>>1)&63 if hevc else unit[0]&31
    _check((kind<48 and unit[1]&7) if hevc else 1<=kind<24,"unsupported_nal")
    if len(unit)<=limit:
        yield unit
        return
    if hevc:
        indicator=bytes(((unit[0]&0x81)|(49<<1),unit[1]))
        start=2
    else:
        indicator=bytes(((unit[0]&0xe0)|28,))
        start=1
    step=limit-len(indicator)-1
    for pos in range(start,len(unit),step):
        flags=(0x80 if pos==start else 0)|(0x40 if pos+step>=len(unit) else 0)
        yield indicator+bytes((kind|flags,))+unit[pos:pos+step]


@dataclass(frozen=True)
class PacketBatch:
    codec: str
    frame: int
    timestamp: int
    packets: tuple[bytes,...] = field(repr=False)


class Packetizer:
    def __init__(self, codec, payload_type, *, ssrc=None, sequence=None, origin=None, mtu=1200):
        _check(codec in (*_VIDEO,"opus") and _uint(payload_type,7) and payload_type>=96)
        self.codec=codec
        self.payload_type=payload_type
        self.ssrc=secrets.randbits(32) if ssrc is None else ssrc
        self.sequence=secrets.randbits(16) if sequence is None else sequence
        self.origin=secrets.randbits(32) if origin is None else origin
        _check(_uint(self.ssrc,32) and _uint(self.sequence,16) and _uint(self.origin,32))
        _check(type(mtu) is int and 256<=mtu<=1500)
        self.mtu=mtu
        self.last_frame=self.sent=self.total_bytes=0
        self.last_pts=-1
        self.generation=None

    def _emit(self, rows):
        output=[]
        for i,(payload,marker,stamp) in enumerate(rows):
            _check(len(payload)<=self.mtu-12 and i<70000,"packet_budget")
            header=_HEADER.pack(128,self.payload_type|(128 if marker else 0),
                                (self.sequence+i)&65535,stamp,self.ssrc)
            output.append(header+payload)
        _check(output)
        self.sequence=(self.sequence+len(output))&65535
        self.total_bytes+=sum(map(len,output))
        self.sent+=len(output)
        return tuple(output)

    def video(self, picture):
        _check(isinstance(picture,VideoPacket) and self.codec==picture.codec and self.codec in _VIDEO)
        _check(type(picture.data) is bytes and len(picture.data)<=_LIMIT and picture.data.startswith(_START))
        _check(_uint(picture.generation,32) and picture.generation and
               _uint(picture.frame,32) and picture.frame>self.last_frame and
               _uint(picture.pts_100ns,63) and picture.pts_100ns>self.last_pts)
        _check(self.generation==picture.generation or self.generation is None and picture.keyframe,
               "keyframe_or_new_track_required")
        stamp=(self.origin+(picture.pts_100ns*9+500)//1000)&0xffffffff
        def chunks():
            pending=None
            start=4
            while start<=len(picture.data):
                end=picture.data.find(_START,start)
                unit=picture.data[start:end if end>=0 else len(picture.data)]
                for part in _fragments(unit,self.codec=="hevc",self.mtu-12):
                    if pending is not None:
                        yield pending,False,stamp
                    pending=part
                if end<0:
                    break
                start=end+4
            _check(pending is not None)
            yield pending,True,stamp
        payloads=self._emit(chunks())
        self.generation=picture.generation
        self.last_frame,self.last_pts=picture.frame,picture.pts_100ns
        return PacketBatch(self.codec,picture.frame,stamp,payloads)

    def opus(self, clip):
        # A finite utterance starts a new track. Ogg pre-skip and the last
        # granule are retained by the caller when gapless replay is required.
        _check(isinstance(clip,OpusClip) and self.codec=="opus" and not self.sent,
               "new_audio_track_required")
        _check(0<len(clip.packets)<=1502)
        packets=self._emit((p,i==0,(self.origin+960*i)&0xffffffff) for i,p in enumerate(clip.packets))
        return PacketBatch("opus",0,self.origin,packets)

    def feedback(self, data, stream):
        """Route only a caller-validated, single RTCP picture loss indication."""
        _check(self.codec in _VIDEO and self.generation is not None and
               self.generation==stream.generation and self.codec==stream.options.codec)
        _check(type(data) is bytes and len(data)==12)
        header,kind,length,_,media=struct.unpack("!BBHII",data)
        _check((header,kind,length,media)==(0x81,206,2,self.ssrc),"unknown_feedback")
        stream.request_keyframe()


def unpack_opus(batch, *, ssrc, payload_type, pre_skip, samples_48k):
    """Reassemble one local utterance. The owner supplies the exact trim.

    This profile has no retransmission, silent gaps or reordered packets.
    Never infer a missing duration from the number of received packets.
    """
    _check(isinstance(batch,PacketBatch) and batch.codec=="opus" and
           type(batch.frame) is int and batch.frame==0 and _uint(batch.timestamp,32)
           and _uint(ssrc,32) and _uint(payload_type,7) and payload_type>=96
           and type(batch.packets) is tuple and 1<=len(batch.packets)<=1502)
    expected=None
    output=[]
    for i,packet in enumerate(batch.packets):
        _check(type(packet) is bytes and 12<len(packet)<=1287)
        version,flags,seq,stamp,source=_HEADER.unpack_from(packet)
        _check(version==128 and source==ssrc and flags==payload_type+(128 if not i else 0))
        _check(stamp==((batch.timestamp+960*i)&0xffffffff) and
               (expected is None or seq==expected),"audio_packet_gap")
        expected=(seq+1)&65535
        output.append(packet[12:])
    return OpusClip.from_packets(tuple(output),pre_skip=pre_skip,samples_48k=samples_48k,serial=ssrc)


def unpack_video(batch, *, ssrc, payload_type):
    """Reassemble one ordered batch for local playback. Drop on any gap."""
    _check(isinstance(batch,PacketBatch) and batch.codec in _VIDEO and 0<len(batch.packets)<=70000)
    hevc=batch.codec=="hevc"
    expected=fragment=None
    output=bytearray()
    for i,packet in enumerate(batch.packets):
        _check(type(packet) is bytes and 12<len(packet)<=1500)
        version,flags,seq,stamp,source=_HEADER.unpack_from(packet)
        _check(version==128 and source==ssrc and stamp==batch.timestamp and (flags&127)==payload_type)
        _check(bool(flags&128)==(i==len(batch.packets)-1),"missing_marker")
        _check(expected is None or seq==expected,"lost_fragment")
        expected=(seq+1)&65535
        data=packet[12:]
        _check(not data[0]&128 and (not hevc or len(data)>1 and data[1]&7))
        mode=(data[0]>>1)&63 if hevc else data[0]&31
        if mode==(49 if hevc else 28):
            n=2 if hevc else 1
            _check(len(data)>n+1)
            fu=data[n]
            start,end=fu&128,fu&64
            kind=fu&(63 if hevc else 31)
            _check(not (start and end) and (kind<48 if hevc else 1<=kind<24 and not fu&32))
            head=(bytes(((data[0]&0x81)|(kind<<1),data[1])) if hevc else bytes(((data[0]&0xe0)|kind,)))
            if start:
                _check(fragment is None)
                output.extend(_START+head)
                fragment=head
            else:
                _check(fragment==head,"lost_start")
            output.extend(data[n+1:])
            if end:
                fragment=None
        else:
            _check(fragment is None and (mode<48 if hevc else 1<=mode<24))
            output.extend(_START+data)
        _check(len(output)<=_LIMIT,"oversize_frame")
    _check(fragment is None,"incomplete_frame")
    return bytes(output)
