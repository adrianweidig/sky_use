"""Nonlinear review of generated low-delay video. No capture, installation or UI."""
from pathlib import Path
import argparse
import json
import shutil
import tempfile

from verify_recordings import LocalClip,VideoPacket,run,source,Image,BytesIO


def spot(path,ffmpeg,probe):
    codec,rows=source(path,probe)
    times=[40*i+3*(i%2) for i in range(len(rows))]
    frames=tuple(VideoPacket(7,i*3+100,(640,360),6800000+times[i]*10000,0.,codec,
                            "fixture",key,None,None,data) for i,(key,data) in enumerate(rows))
    review=LocalClip(25,frames,()).review()
    # Sequential independent reference from the beginning of the elementary stream.
    if codec=="jpeg":
        baseline=[]
        for _,raw in rows:
            with Image.open(BytesIO(raw),formats=("JPEG",)) as image:
                baseline.append(image.convert("RGB").tobytes())
    else:
        fmt="hevc" if codec=="hevc" else "h264"
        raw=run([ffmpeg,"-v","error","-nostdin","-protocol_whitelist","pipe","-f",fmt,
                 "-i","pipe:0","-fps_mode","passthrough","-pix_fmt","rgb24","-f","rawvideo","pipe:1"],
                 path.parent,path.read_bytes())
        stride=640*360*3
        if len(raw)!=stride*len(frames):
            raise ValueError("unusable_sequential_reference")
        baseline=[raw[i*stride:(i+1)*stride] for i in range(len(frames))]
    if len(frames)!=18 or not all(frames[i].keyframe for i in (0,9)):
        raise ValueError("fixture_changed")
    positions=[
        (17,review.at(times[17]+5,ffmpeg=ffmpeg)),
        (0,review.at(0,ffmpeg=ffmpeg)),
        (10,review.after(7,frames[9].frame,ffmpeg=ffmpeg)),
        (8,review.at(times[9]-1,ffmpeg=ffmpeg)),
        (9,review.at(times[9],ffmpeg=ffmpeg)),
        (6,review.after(7,frames[5].frame+1,ffmpeg=ffmpeg)),
    ]
    for i,still in positions:
        if (still.frame!=frames[i].frame or still.elapsed_100ns!=times[i]*10000
                or still.generation!=7 or still.image.tobytes()!=baseline[i]):
            raise ValueError(f"{path.name} mismatched picture {i}")
    return dict(name=path.name,codec=codec,verified=len(positions),
                keyframes=sum(f.keyframe for f in frames),indices=[i for i,_ in positions])


def trials(exe):
    ffmpeg,probe=map(shutil.which,("ffmpeg","ffprobe"))
    if not ffmpeg or not probe:
        raise ValueError("local_decoder_required")
    with tempfile.TemporaryDirectory(prefix="clip-review-",dir=exe.parent) as tmp:
        run([str(exe),"--fixtures"],tmp)
        paths=[Path(tmp)/"bars.jpeg",*sorted(Path(tmp).glob("fixture-*"))]
        if len(paths)<7:
            raise ValueError("missing_fixture")
        return [spot(path,ffmpeg,probe) for path in paths]


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runner",type=Path)
    print(json.dumps(trials(parser.parse_args().runner.resolve(strict=True)),indent=2))
