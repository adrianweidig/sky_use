"""Independent, device-free MKV decode of locally generated encoder fixtures."""
from io import BytesIO
import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.encoded_video import VideoPacket
from skydive_pipeline.local_recording import LocalClip
from skydive_pipeline.media_audio import AudioBlock


def run(argv, folder, data=None):
    env={k:v for k,v in os.environ.items() if k.upper()!="FFREPORT"}
    return subprocess.run(argv,cwd=folder,check=True,input=data,stdout=subprocess.PIPE,timeout=60,
                          env=env,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout


def source(path, probe):
    if path.suffix==".jpeg":
        rows=[]
        for i in range(18):
            im=Image.new("RGB",(640,360),"#212121")
            ImageDraw.Draw(im).rectangle((16+28*i,180,47+28*i,359),fill="#9b9b9b")
            buf=BytesIO()
            im.save(buf,format="JPEG",quality=95)
            rows.append((True,buf.getvalue()))
        return "jpeg",rows
    fmt="hevc" if path.suffix==".hevc" else "h264"
    records=json.loads(run([probe,"-v","error","-f",fmt,"-show_entries","packet=pos,size,flags",
                             "-of","json",path.name],path.parent))["packets"]
    data=path.read_bytes()
    rows=[("K" in o["flags"],data[int(o["pos"]):int(o["pos"])+int(o["size"])]) for o in records]
    return "h264_baseline" if path.suffix==".baseline" else fmt,rows


def verify(path, ffmpeg, probe):
    codec,rows=source(path,probe)
    times=[40*i+3*(i%2) for i in range(18)]
    video=tuple(VideoPacket(7,i+1,(640,360),times[i]*10_000,0.,codec,"fixture",key,None,None,data)
                for i,(key,data) in enumerate(rows))
    # A bipolar pulse in the same sample slot within each block checks sample
    # order, exact preservation, channel mapping and silence between pulses.
    audio=tuple(AudioBlock(i*960,48000,struct.pack("<hh",325+i,-325-i)+bytes(1916)) for i in range(36))
    binary=LocalClip(25,video,audio).matroska()
    def pipe(app,*args):
        return run([app,"-v","error","-protocol_whitelist","pipe","-f","matroska","-i","pipe:0",
                    *args],path.parent,binary)
    info=json.loads(pipe(probe,"-show_entries","packet=pts_time,stream_index,flags:stream=codec_name,width,height,sample_rate",
                          "-of","json"))
    packets=[row for row in info["packets"] if row["stream_index"]==0]
    stamps=[round(float(row["pts_time"])*10000) for row in packets]
    if stamps!=[ms*10 for ms in times] or not all("K" in packets[i]["flags"] for i in (0,9)):
        raise ValueError(f"{path.name} video timestamps or keyframes")
    if info["streams"][1]["sample_rate"]!="48000":
        raise ValueError("audio rate")
    sound=pipe(ffmpeg,"-xerror","-map","0:a:0","-c:a","pcm_s16le","-f","s16le","pipe:1")
    if sound!=b"".join(row.data for row in audio):
        raise ValueError("audio samples")
    raw=pipe(ffmpeg,"-xerror","-map","0:v:0","-fps_mode","passthrough","-pix_fmt","yuv420p","-f","rawvideo","pipe:1")
    stride=640*360*3//2
    if len(raw)!=stride*18:
        raise ValueError("frame count")
    for i in range(18):
        if abs(raw[i*stride+230*640+32+28*i]-149)>15:
            raise ValueError("out-of-order video")
    return dict(name=path.name,codec=codec,frames=len(video),samples=len(sound)//2,
                matched_timestamps=len(stamps),bytes=len(binary))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runner",type=Path)
    args=parser.parse_args()
    ffmpeg,probe=map(shutil.which,("ffmpeg","ffprobe"))
    if not ffmpeg or not probe:
        parser.error("existing ffmpeg and ffprobe binaries are required")
    with tempfile.TemporaryDirectory(prefix="recording-",dir=args.runner.resolve().parent) as tmp:
        run([str(args.runner.resolve()),"--fixtures"],tmp)
        paths=[Path(tmp)/"bars.jpeg",*sorted(Path(tmp).glob("fixture-*"))]
        if len(paths)<7:
            raise ValueError("H.264 fixture generation incomplete")
        print(json.dumps([verify(p,ffmpeg,probe) for p in paths],indent=2))


if __name__=="__main__":
    main()
