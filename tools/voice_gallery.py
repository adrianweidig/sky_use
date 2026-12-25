"""Rebuild the public AI voice examples in a new directory, without any playback or recording."""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import voice_check as lab


def convert(args, data):
    return subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", *args],
                          input=data, capture_output=True, timeout=15, check=True).stdout


def encode(lang, slot, voice, file):
    convert(["-f", "s16le", "-ar", str(voice.rate), "-ac", "1", "-i", "pipe:0",
             "-vn", "-map_metadata", "-1", "-metadata", f"title=SkyUse AI voice {lab.catalog.PRESETS[slot]} {lang}",
             "-b:a", "80k", "-c:a", "libmp3lame", "-n", str(file)], voice.pcm)


def describe(slot, file):
    """Measure 48 peak envelopes from the final compressed clip for its progress display."""
    import numpy as np

    pcm = convert(["-i", str(file), "-vn", "-ar", "8000", "-ac", "1", "-f", "s16le", "pipe:1"], b"")
    samples = np.abs(np.frombuffer(pcm, "<i2").astype(np.int32))
    if not 240 < len(samples) <= 200000 or not 32 < int(samples.max()) < 32767:
        raise ValueError(f"Invalid audio for {slot}")
    peaks = [max(1, round(20 * math.sqrt(float(t.max()) / int(samples.max()))))
             for t in np.array_split(samples, 48)]
    return dict(name=lab.catalog.PRESETS[slot], slot=slot, ms=round(len(samples)/8),
                peaks=peaks, clip=base64.b64encode(file.read_bytes()).decode("ascii"))


def publish(lang, clips, target):
    order = ("M5", "F5", "F1", "M1", "F2", "M2", "M3", "F3", "F4", "M4")
    items = [describe(slot, clips / f"{lang}-{slot}.mp3") for slot in order]
    data = dict(language=lang, greeting=lab.live_voice.SAY_YES[lang], generatedByAI=True, voices=items)
    with (target / (lang + ".json")).open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def build(target):
    if not shutil.which("ffmpeg"):
        raise SystemExit("FFmpeg with libmp3lame is required.")
    target.mkdir(mode=0o700, exist_ok=False)
    with tempfile.TemporaryDirectory() as tmp:
        clips = Path(tmp)

        def collect(lang, slot, _text, reply):
            encode(lang, slot, reply, clips / f"{lang}-{slot}.mp3")

        result = asyncio.run(lab.check(sample=collect))
        for code in sorted({r["language"] for r in result["rows"]}):
            publish(code, clips, target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="A new, empty output directory to create")
    build(parser.parse_args().directory)
