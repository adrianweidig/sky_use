"""Round-trip synthetic German phrases through SkyUse and a private Windows recognizer."""
from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.media_audio import encode_opus, OpusClip
from skydive_pipeline.media_packets import Packetizer, unpack_opus
from skydive_pipeline.audio_meter import levels


def call(args,data=b"",seconds=30):
    return subprocess.run(args,check=True,input=data,stdout=subprocess.PIPE,timeout=seconds,
                          creationflags=subprocess.CREATE_NO_WINDOW).stdout


def pcm(source,ffmpeg,fmt):
    return call([ffmpeg,"-nostdin","-hide_banner","-loglevel","error","-protocol_whitelist","pipe",
                 "-f",fmt,"-i","pipe:0","-vn","-ac","1","-ar","16000","-f","s16le","pipe:1"],source)


def check(ok,what):
    if not ok:
        raise ValueError(what)


def synthetic(exe):
    data=BytesIO(call([exe,"render"]))
    while row:=data.read(12):
        voice,phrase,length=struct.unpack("<III",row)
        sample=data.read(length)
        check(voice<3 and phrase<8 and 44<=len(sample)==length<=4_000_000,"invalid_sample")
        yield voice,phrase,sample


def trials(exe):
    ffmpeg=shutil.which("ffmpeg")
    check(ffmpeg is not None,"local_ffmpeg_required")
    rows=[]
    samples=bytearray()
    for voice,phrase,data in synthetic(exe):
        original=pcm(data,ffmpeg,"wav")
        check(0<len(original)<=16000*2*7 and any(original),"silent_or_oversized")
        meter=list(levels(original,16000))
        check(any(level.active for level in meter),"undetected_speech")
        clip=encode_opus(original,16000,ffmpeg=ffmpeg)
        sender=Packetizer("opus",111,ssrc=23,sequence=65533,origin=0xffffff01)
        batch=sender.opus(clip)
        restored=unpack_opus(batch,ssrc=23,payload_type=111,
                             pre_skip=clip.pre_skip,samples_48k=clip.samples_48k)
        check(OpusClip.from_ogg(restored.ogg).packets==clip.packets,"changed_packets")
        back=pcm(restored.ogg,ffmpeg,"ogg")
        check(abs(len(back)-len(original))<=2 and any(back),"unexpected_duration")
        for sample in (original,back):
            padded=bytes(6400)+sample+bytes(25600)
            samples.extend(struct.pack("<I",len(padded)))
            samples.extend(padded)
        rows.append(dict(voice=voice,phrase=phrase,samples=len(original)//2,
                         packets=len(clip.packets),meter=len(meter)))
    check(bool(rows),"no_voices")
    results=call([exe,"recognize"],bytes(samples),seconds=120)
    codes=[int(x) for x in results.splitlines()]
    check(len(codes)==len(rows)*2,"missing_decision")
    for row,raw,decoded in zip(rows,codes[::2],codes[1::2]):
        row.update(raw=raw,decoded=decoded)
    return dict(method="offline-de-commands-v1",examples=len(rows),voices=len(rows)//8,
                accepted_before=sum(r["raw"]==r["phrase"] for r in rows),
                accepted_after=sum(r["decoded"]==r["phrase"] for r in rows),
                same_decision=sum(r["raw"]==r["decoded"] for r in rows),
                packets=sum(r["packets"] for r in rows),results=rows)


if __name__=="__main__":
    if len(sys.argv)!=2 or sys.platform!="win32":
        raise SystemExit("Pass the local Windows speech_stream.exe test executable")
    print(json.dumps(trials(Path(sys.argv[1]).resolve(strict=True)),indent=2))
