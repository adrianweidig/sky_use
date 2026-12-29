"""Opt-in acoustic regression using a local Freefall Git checkout or mirror.

No microphone, ASR, model download, saved profile, speaker, network or input.
A perturbed clip is a regression fixture, never a speaker acceptance rate.
"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src")]
from freefall.audio.sources import resample
from skydive_pipeline import wake_audio, wake_pattern


def fixture(source, name):
    revision = json.loads((ROOT / "tools/freefall/pin.json").read_bytes())["revision"]
    data = subprocess.check_output(
        ["git", "-C", str(source), "--no-replace-objects", "cat-file", "blob",
         f"{revision}:tests/fixtures/{name}.wav"],
        env=dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0"), timeout=10)
    with wave.open(io.BytesIO(data), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getnframes() > 480000:
            raise ValueError("Unexpected speech fixture")
        raw = resample(wav.readframes(wav.getnframes()), wav.getframerate(), 16000)
    return np.frombuffer(raw, "<i2").astype("f")


def capture(clip, *, speed=1., gain=.21, idle=6, noise=None, learning=False, packet_ms=30):
    axis = np.arange(len(clip))
    y = np.interp(np.arange(0, len(clip), speed), axis, clip)
    samples = np.pad(y * gain, (16000 * idle, 22080))
    if noise is not None:
        background = np.random.default_rng(907).normal(size=len(samples))
        if noise == "fan":
            background = np.convolve(background, np.ones(10) / np.sqrt(10), "same")
        elif noise == "hum":
            background = np.sin(np.arange(len(samples)) * 2 * np.pi * 90 / 16000) * np.sqrt(2)
        samples += background * 32768 * 10**(-42/20)
    raw = np.rint(samples).astype("<i2").tobytes()
    segment = wake_audio.Segments(verify=not learning)
    block = packet_ms * 32
    for start in range(0, len(raw) - block + 1, block):
        result = segment.feed(raw[start:start+block], fast=False)
        if result is not None:
            return result
    return b""


def check(source):
    target = fixture(source, "voice-bench/scroll")
    bank = [wake_pattern.analyze(capture(target, speed=1/(1+.015*j), gain=.28, idle=1,
                                         learning=True))[0] for j in range(-2, 3)]
    detector = wake_pattern.Detector(bank)
    results = {}
    for kind in ("hum", "fan", "white"):
        for ms in (10, 30, 60, 100):
            candidate = capture(target, noise=kind, packet_ms=ms)
            if not candidate:
                raise AssertionError(f"Lost word after steady {kind}")
            hit = detector.matches(candidate)
            results[f"{kind}_{ms}ms"] = {"duration_ms": len(candidate)//32, "matched": hit}
            if kind != "white" and not hit:
                raise AssertionError(results)
    negatives = ("voice-bench/search", "voice/en_stop", "voice/fr_stop", "voice/ar_stop",
                 "voice/cough", "voice/silence")
    for name in negatives:
        clip = fixture(source, name)
        for ms in (10, 30, 60, 100):
            if detector.matches(capture(clip, noise="fan", packet_ms=ms)):
                raise AssertionError(f"Unrelated clip matched: {name} at {ms} ms")
    return {"target": results, "negative_clips": len(negatives), "negatives_rejected": 4 * len(negatives)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    print(json.dumps(check(parser.parse_args().source.resolve(strict=True))))
