"""Inspect a retained SkyUse clip without a display, audio device or new capture.

Accept only LocalClip objects from the owning application. The optional
video decoder runs only on explicit request with a trusted local executable.
No archive import, general-purpose media player or input capability.
"""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass,field
from io import BytesIO
import os
from pathlib import Path
import subprocess

from PIL import Image

from .encoded_video import VideoPacket
from .local_recording import LocalClip,_check,_config


@dataclass(frozen=True)
class Sample:
    generation: int
    frame: int
    elapsed_100ns: int
    image: Image.Image = field(repr=False,compare=False)


def _index(clip):
    _check(type(clip) is LocalClip and type(clip.fps) is int and 1<=clip.fps<=120
           and type(clip.frames) is tuple and 1<=len(clip.frames)<=14400,"invalid_clip")
    first=clip.frames[0]
    _check(type(first) is VideoPacket and first.keyframe is True and type(first.codec) is str
           and first.codec in ("jpeg","h264","h264_baseline","hevc"),"invalid_start")
    _check(type(first.size) is tuple and len(first.size)==2 and all(
           type(n) is int and 4<=n<=8192 for n in first.size)
           and first.size[0]*first.size[1]<=16777216,"invalid_size")
    total=0
    keys=[]
    times=[]
    frames=[]
    for i,packet in enumerate(clip.frames):
        _check(type(packet) is VideoPacket and type(packet.generation) is int
               and packet.generation==first.generation and 0<packet.generation<2**32
               and packet.size==first.size and packet.codec==first.codec
               and type(packet.keyframe) is bool and type(packet.data) is bytes and packet.data,
               "changed_stream")
        _check(type(packet.frame) is int and 0<packet.frame<2**64
               and type(packet.pts_100ns) is int and 0<=packet.pts_100ns<2**63
               and (not i or (packet.frame>frames[-1] and packet.pts_100ns>times[-1])),
               "invalid_order")
        total+=len(packet.data)
        _check(total<=128<<20 and packet.pts_100ns-first.pts_100ns<=1200000000,"clip_limit")
        if first.codec=="jpeg":
            _check(packet.keyframe and packet.data.startswith(b"\xff\xd8")
                   and packet.data.endswith(b"\xff\xd9"),"invalid_jpeg")
        else:
            _check(packet.data.startswith(b"\x00\x00\x00\x01"),"invalid_annex_b")
        if packet.keyframe:
            keys.append(i)
        times.append(packet.pts_100ns)
        frames.append(packet.frame)
    return tuple(keys),tuple(times),tuple(frames)


def _picture(clip,key,index,ffmpeg):
    packet=clip.frames[index]
    if packet.codec=="jpeg":
        with Image.open(BytesIO(packet.data),formats=("JPEG",)) as image:
            _check(image.size==packet.size,"invalid_picture_size")
            return image.convert("RGB")
    _check(ffmpeg is not None,"local_decoder_required")
    exe=Path(ffmpeg)
    _check(exe.is_absolute() and not str(exe).startswith(("\\\\","//")) and
           exe.name.casefold() in ("ffmpeg","ffmpeg.exe") and exe.is_file(),"local_decoder_required")
    w,h=packet.size
    count=index-key+1
    _check(count<=7200 and count*w*h<=1_200_000_000,"review_span_too_large")
    _config(clip.frames[key])  # parameter sets must occur in the sought group
    payload=b"".join(p.data for p in clip.frames[key:index+1])
    fmt="hevc" if packet.codec=="hevc" else "h264"
    # The entire input consists of known local packets, never a path or URL.
    # Parse a PPM header too, so a swapped size with the same area is rejected.
    args=[str(exe),"-nostdin","-hide_banner","-loglevel","error","-xerror",
          "-protocol_whitelist","pipe","-max_pixels",str(((w+63)//64*64)*((h+63)//64*64)),
          "-threads","2","-f",fmt,"-i","pipe:0","-map","0:v:0","-an","-sn","-dn",
          "-filter_threads","1","-vf",f"select=eq(n\\,{count-1})",
          "-frames:v","1","-pix_fmt","rgb24","-c:v","ppm","-f","image2pipe","pipe:1"]
    env={k:v for k,v in os.environ.items() if k.upper()!="FFREPORT"}
    try:
        job=subprocess.run(args,input=payload,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                           timeout=12,env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    except (OSError,subprocess.TimeoutExpired):
        raise ValueError("review_decoder_unavailable") from None
    header=f"P6\n{w} {h}\n255\n".encode("ascii")
    _check(job.returncode==0 and job.stdout.startswith(header)
           and len(job.stdout)==len(header)+w*h*3,"invalid_review_picture")
    return Image.frombytes("RGB",(w,h),job.stdout[len(header):])


class ClipReview:
    """Clip-relative video lookup only. Never infer success, focus, or authority."""
    def __init__(self,clip):
        self._keys,self._times,self._frames=_index(clip)
        self._clip=clip

    def _get(self,index,ffmpeg):
        packet=self._clip.frames[index]
        key=self._keys[bisect_right(self._keys,index)-1]
        image=_picture(self._clip,key,index,ffmpeg)
        return Sample(packet.generation,packet.frame,packet.pts_100ns-self._times[0],image)

    def at(self,elapsed_ms,*,ffmpeg=None):
        """Return the last picture presented at that time, respecting irregular PTS."""
        _check(type(elapsed_ms) is int and 0<=elapsed_ms<=121000,"invalid_position")
        when=self._times[0]+elapsed_ms*10000
        _check(when<self._times[-1]+round(10000000/self._clip.fps),"outside_clip")
        return self._get(bisect_right(self._times,when)-1,ffmpeg)

    def after(self,generation,frame,*,ffmpeg=None):
        """First retained picture strictly after a local input receipt on this stream.

        Callers must supply the matching owner and crop. A generation number
        alone cannot prove ownership. Missing frames are never synthesized.
        """
        _check(type(generation) is int and generation==self._clip.frames[0].generation,
               "changed_generation")
        _check(type(frame) is int and self._frames[0]<=frame<self._frames[-1],"outside_clip")
        return self._get(bisect_right(self._frames,frame),ffmpeg)
