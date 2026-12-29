"""Opt-in in-memory audio for local media consumers. No device or endpoint access.

The caller supplies consented mono PCM16. An optional installed FFmpeg program
accepts only raw PCM on stdin and returns Ogg Opus on stdout. No shell is used.
"""
from __future__ import annotations

from array import array
from dataclasses import dataclass, field
import math
import os
from pathlib import Path
import struct
import subprocess
import sys


def _check(ok, reason="invalid_local_audio"):
    if not ok:
        raise ValueError(reason)


def _values(data):
    out=array("h",data)
    if sys.byteorder!="little":
        out.byteswap()
    return out


@dataclass(frozen=True)
class AudioBlock:
    sample: int
    rate: int
    data: bytes = field(repr=False)


class Mixer:
    """Mix aligned 20 ms frames, with up to 60 ms of inter-source reordering.

    Sample positions are on this mixer's local timeline. A missing track
    contributes zero, never a repeated sample from an old speech turn.
    """
    def __init__(self, *, rate, levels, start=0, reorder=3, meter=False):
        _check(type(rate) is int and rate in (8000,12000,16000,22050,24000,32000,44100,48000))
        _check(type(levels) is dict and levels and levels.keys()<={"microphone","system"}
               and all(type(v) in (float,int) and 0<=v<=2 for v in levels.values()))
        _check(type(start) is int and 0<=start<2**60 and type(reorder) is int and 0<=reorder<=10)
        self.rate,self.levels,self.cursor,self.reorder=rate,dict(levels),start,reorder
        _check(type(meter) is bool)
        if meter:
            from .audio_meter import AudioMeter
            self.meter=AudioMeter(rate)
        else:
            self.meter=None
        self.length=rate//50
        self.last=start-self.length
        self.dropped=self.missing=self.clipped=0
        self.pending={}
        self.closed=False

    def push(self, source, sample, data):
        _check(not self.closed and type(source) is str and source in self.levels,"source_not_enabled")
        _check(type(data) is bytes and 0<len(data)<=self.length*2*50 and len(data)%(2*self.length)==0)
        _check(type(sample) is int and 0<=sample<2**60 and (sample-self.cursor)%self.length==0)
        count=len(data)//(self.length*2)
        _check(sample<=self.cursor+50*self.length,"audio_discontinuity")
        rows=[sample+i*self.length for i in range(count)]
        _check(all(source not in self.pending.get(s,{}) for s in rows),"duplicate_audio")
        for i,s in enumerate(rows):
            if s<self.cursor:
                self.dropped+=1
                continue
            self.pending.setdefault(s,{})[source]=data[2*i*self.length:2*(i+1)*self.length]
            self.last=max(self.last,s)
        return tuple(self._drain(False))

    def _drain(self, flush):
        while self.cursor<=self.last:
            tracks=self.pending.get(self.cursor,{})
            if not flush and len(tracks)<len(self.levels) and self.last-self.cursor<self.reorder*self.length:
                break
            self.missing+=len(self.levels)-len(tracks)
            sources=[(_values(data),self.levels[name]) for name,data in tracks.items()]
            output=array("h")
            for i in range(self.length):
                sample=round(sum(values[i]*gain for values,gain in sources))
                if not -32768<=sample<=32767:
                    self.clipped+=1
                    sample=max(-32768,min(32767,sample))
                output.append(sample)
            if sys.byteorder!="little":
                output.byteswap()
            block=AudioBlock(self.cursor,self.rate,output.tobytes())
            if self.meter:
                self.meter.push(block)
            self.pending.pop(self.cursor,None)
            self.cursor+=self.length
            yield block

    def finish(self):
        _check(not self.closed)
        self.closed=True
        return tuple(self._drain(True))

    def close(self):
        self.closed=True
        self.pending.clear()
        if self.meter:
            self.meter.clear()


def _entry(byte):
    value=byte<<24
    for _ in range(8):
        value=((value<<1)^(0x04C11DB7 if value&0x80000000 else 0))&0xffffffff
    return value


_OGG_TABLE=tuple(_entry(byte) for byte in range(256))


def _page_crc(data):
    # Ogg's non-reflected, zero-initialized page checksum, RFC 3533.
    value=0
    for byte in data:
        value=((value<<8)&0xffffffff)^_OGG_TABLE[(value>>24)^byte]
    return value


def _page(packet,index,serial,flags,granule):
    count,last=divmod(len(packet),255)
    segments=b"\xff"*count+bytes([last])
    header=struct.pack("<4sBBQIIIB",b"OggS",0,flags,granule,serial,index,0,len(segments))
    data=bytearray(header+segments+packet)
    struct.pack_into("<I",data,22,_page_crc(data))
    return data


def _access_units(packets,skip,end):
    _check(type(packets) is tuple and 1<=len(packets)<=1502 and
           type(skip) is int and 0<=skip<65536 and type(end) is int and
           skip<end<=len(packets)*960 and end>(len(packets)-1)*960,"invalid_opus_duration")
    for packet in packets:
        _check(type(packet) is bytes and 1<=len(packet)<=1275,"invalid_opus_packet")
        # A single 20 ms, mono frame. Audio contents are checked by the decoder.
        _check((packet[0]&7)==0 and packet[0]>>3 in (1,5,9,13,15,19,23,27,31),"unexpected_opus_packet")


@dataclass(frozen=True)
class OpusClip:
    """One bounded utterance. Do not concatenate independent encoder timelines."""
    ogg: bytes = field(repr=False)
    packets: tuple[bytes,...] = field(repr=False)
    pre_skip: int
    samples_48k: int

    @classmethod
    def from_packets(cls,packets,*,pre_skip,samples_48k,serial):
        """One ordered 20 ms mono track. Preserve beginning and end trimming."""
        _check(type(pre_skip) is int and type(samples_48k) is int and
               type(serial) is int and 0<=serial<=0xffffffff)
        end=pre_skip+samples_48k
        _access_units(packets,pre_skip,end)
        head=struct.pack("<8sBBHIhB",b"OpusHead",1,1,pre_skip,48000,0,0)
        vendor=b"SkyUse"
        tags=b"OpusTags"+struct.pack("<I",len(vendor))+vendor+bytes(4)
        pages=[_page(head,0,serial,2,0),_page(tags,1,serial,0,0)]
        for i,packet in enumerate(packets,1):
            final=i==len(packets)
            pages.append(_page(packet,i+1,serial,4 if final else 0,end if final else i*960))
        return cls(b"".join(pages),packets,pre_skip,samples_48k)

    @classmethod
    def from_ogg(cls, data):
        # Parse only the simple single-stream, mono, 20 ms encoder profile
        # emitted below. This function is not a general Ogg file reader.
        _check(type(data) is bytes and 0<len(data)<=2_000_000)
        pos=index=0
        serial=end=None
        records=[]
        pending=bytearray()
        while pos<len(data):
            _check(pos+27<=len(data) and data[pos:pos+5]==b"OggS\x00" and end is None,"invalid_ogg")
            start=pos
            flags,granule,track,seq,checksum,count=struct.unpack_from("<BQIIIB",data,pos+5)
            if serial is None:
                serial=track
            _check(serial==track and seq==index and flags<=7 and bool(flags&2)==(index==0)
                   and bool(flags&1)==bool(pending),"invalid_page")
            index+=1
            pos+=27
            _check(pos+count<=len(data))
            lengths=data[pos:pos+count]
            pos+=count
            for n in lengths:
                _check(pos+n<=len(data) and len(pending)+n<=8192)
                pending.extend(data[pos:pos+n])
                pos+=n
                if n<255:
                    records.append(bytes(pending))
                    pending.clear()
                    _check(len(records)<=1510)
            page=data[start:start+22]+bytes(4)+data[start+26:pos]
            _check(_page_crc(page)==checksum,"invalid_page_checksum")
            if flags&4:
                end=granule
        _check(not pending and end is not None and len(records)>=3,"truncated_ogg")
        head,tags,*packets=records
        _check(len(head)==19 and head[:10]==b"OpusHead\x01\x01" and head[18]==0
               and tags.startswith(b"OpusTags"),"invalid_opus_header")
        skip=struct.unpack_from("<H",head,10)[0]
        packets=tuple(packets)
        _access_units(packets,skip,end)
        return cls(data,packets,skip,end-skip)


def encode_opus(pcm, rate, *, ffmpeg, bitrate=48000):
    """Use a trusted absolute local executable supplied by the session owner."""
    _check(type(pcm) is bytes and type(rate) is int and 8000<=rate<=96000 and
           not len(pcm)%2 and 0<len(pcm)<=60*rate)
    _check(type(bitrate) is int and 12000<=bitrate<=128000)
    exe=Path(ffmpeg)
    _check(exe.is_absolute() and not str(exe).startswith(("\\\\","//")) and
           exe.name.casefold() in ("ffmpeg","ffmpeg.exe") and exe.is_file(),"local_encoder_required")
    args=[str(exe),"-nostdin","-hide_banner","-loglevel","error","-protocol_whitelist","pipe",
          "-f","s16le","-ar",str(rate),"-ac","1","-i","pipe:0","-map_metadata","-1",
          "-vn","-ar","48000","-ac","1","-c:a","libopus","-b:a",str(bitrate),
          "-application","voip","-frame_duration","20","-page_duration","20000","-f","opus","pipe:1"]
    # Do not let an inherited FFREPORT ask the child for a trace file.
    env={k:v for k,v in os.environ.items() if k.upper()!="FFREPORT"}
    try:
        job=subprocess.run(args,input=pcm,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                           creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),timeout=15,env=env)
    except (OSError,subprocess.TimeoutExpired):
        raise RuntimeError("local_opus_unavailable") from None
    if job.returncode:
        raise RuntimeError("local_opus_unavailable")
    clip=OpusClip.from_ogg(job.stdout)
    _check(abs(clip.samples_48k-round(len(pcm)/2*48000/rate))<=1,"opus_sample_count")
    return clip
