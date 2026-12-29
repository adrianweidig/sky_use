"""Independent offline decode check for the optional native encoder fixture runner."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from skydive_pipeline.encoded_video import VideoPacket
from skydive_pipeline.media_packets import Packetizer, unpack_video


def run(argv, directory):
    return subprocess.run(argv, cwd=directory, check=True, stdout=subprocess.PIPE,
                          stdin=subprocess.DEVNULL, timeout=60).stdout


def verify(file, ffmpeg, ffprobe):
    fmt = "hevc" if file.suffix == ".hevc" else "h264"
    probe = json.loads(run([ffprobe, "-v", "error", "-f", fmt, "-show_streams", "-show_packets",
                          "-show_entries", "packet=pos,size,flags:stream=profile,width,height",
                          "-of", "json", file.name], file.parent))
    stream, = probe["streams"]
    if file.suffix == ".baseline" and stream["profile"] != "Constrained Baseline":
        raise RuntimeError("unverified constrained baseline")
    packets = probe["packets"]
    keys = [i for i, p in enumerate(packets) if "K" in p["flags"]]
    if (stream["width"], stream["height"]) != (640, 360) or len(packets) != 18 or not {0, 9} <= set(keys):
        raise RuntimeError("unexpected frame sequence")
    # Local pre-transport RTP round trip. Feed the reassembled output to an
    # independent decoder. No peer, signaling, socket or remote destination.
    source=file.read_bytes()
    codec="h264_baseline" if file.suffix==".baseline" else fmt
    track=Packetizer(codec,96,ssrc=317,sequence=65533,origin=0,mtu=512)
    restored=bytearray()
    for i,meta in enumerate(packets):
        begin=int(meta["pos"])
        frame=VideoPacket(7,i+1,(640,360),i*10_000_000//30,0.,codec,"fixture",i in keys,
                          2_000_000,None,source[begin:begin+int(meta["size"])])
        burst=track.video(frame)
        restored.extend(unpack_video(burst,ssrc=317,payload_type=96))
    if restored!=source:
        raise RuntimeError("packetization changed the stream")
    playback=file.with_suffix(".playback")
    playback.write_bytes(restored)
    # Start over from the second requested IDR without the decoder's previous state.
    resume = file.with_suffix(".resume")
    resume.write_bytes(restored[int(packets[9]["pos"]):])
    peak = 0
    for start, clip in ((0, playback), (9, resume)):
        raw = run([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-f", fmt, "-i", clip.name,
                   "-pix_fmt", "yuv420p", "-f", "rawvideo", "pipe:1"], file.parent)
        stride = 640*360*3//2
        if len(raw) != (18-start)*stride:
            raise RuntimeError("decode length or restart failure")
        for frame in range(start, 18):
            def y(x, row):
                return raw[(frame-start)*stride+640*row+x]
            for i, expected in enumerate((16, 235, 63, 173, 32)):
                peak = max(peak, abs(y(64+i*128, 112)-expected))
            peak = max(peak, abs(y(32+frame*28, 230)-149))
            if peak > 15:
                raise RuntimeError(f"unexpected luminance or motion at frame {frame}, error {peak}")
    return dict(name=file.name, profile=stream["profile"], keys=keys, decoded=18, restarted=9, peak_y=peak,
                rtp_packets=track.sent, bytes_reconstructed=len(restored))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runner", type=Path)
    args = parser.parse_args()
    ffmpeg, ffprobe = (shutil.which(name) for name in ("ffmpeg", "ffprobe"))
    if not ffmpeg or not ffprobe:
        parser.error("this independent test requires existing ffmpeg and ffprobe binaries")
    with tempfile.TemporaryDirectory(prefix="codec-check-", dir=args.runner.resolve().parent) as tmp:
        log = run([str(args.runner.resolve()), "--fixtures"], tmp).decode("utf-8")
        files = sorted(Path(tmp).glob("fixture-*"))
        if len(files) < 6:
            raise RuntimeError("missing H.264 fixtures")
        print(json.dumps({"encoder": log.strip().splitlines(),
                          "decode": [verify(f, ffmpeg, ffprobe) for f in files]}, indent=2))


if __name__ == "__main__":
    main()
