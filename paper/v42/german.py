"""Continuous German negative controls for pinned, local speech archives."""
import argparse
import asyncio
import base64
import copy
import hashlib
import json
from pathlib import Path
import struct
import sys
import tarfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from names import train, wake_audio

# Google FLEURS, de_de test, revision 70bb2e84b976b7e960aa89f1c648e09c59f894dd.
FILES = {
    "table": "82fab72c58a347345675c238f2492bb997105a4ab45d69e2a2b34ed29082fa97",
    "audio": "e86b42dfcdef749926cd92135045f87c25966c09e50d01c401adb04ee7d8628f",
}
RATE = 16000
SIZE = 960  # bytes in one 30 ms packet
WORDS = ("Jarvis", "Hey Jarvis")


def verify(stream, target):
    if hashlib.file_digest(stream, "sha256").hexdigest() != FILES[target]:
        raise ValueError(f"Incorrect FLEURS {target} file")
    stream.seek(0)


def negative_clips(options):
    with options.table.open("rb") as table:
        verify(table, "table")
        labels = {}
        for line in table.read().decode("utf8").splitlines():
            _, name, text, normalized, _, samples, _ = line.split("\t")
            if "jarvis" in (text + normalized).casefold():
                raise ValueError("Wake name in reference transcripts")
            labels["test/" + name] = int(samples)
    if len(labels) != 862:
        raise ValueError("Incomplete manifest")
    with options.audio.open("rb") as source:
        verify(source, "audio")
        with tarfile.open(fileobj=source, mode="r|gz") as archive:
            for info in archive:
                if info.isdir():
                    continue
                count = labels.pop(info.name)
                if not info.isfile() or not 0 < count <= 60 * RATE or info.size != 58 + 4 * count:
                    raise ValueError("Invalid archive entry")
                with archive.extractfile(info) as clip:
                    data = clip.read(info.size)
                if (data[:4] != b"RIFF" or data[8:16] != b"WAVEfmt " or data[50:54] != b"data"
                        or struct.unpack_from("<HHIIHH", data, 20) != (3, 1, RATE, 64000, 4, 32)):
                    raise ValueError("Expected 16 kHz mono float WAV")
                audio = np.frombuffer(data, "<f4", count=count, offset=58)
                if not np.isfinite(audio).all():
                    raise ValueError("Non-finite samples")
                yield np.clip(np.rint(audio * 32768), -32768, 32767).astype("<i2").tobytes()
    if labels:
        raise ValueError("Missing test audio")


def candidates(segment, data):
    for i in range(0, len(data) - SIZE + 1, SIZE):
        phrase = segment.feed(data[i:i+SIZE], fast=True)
        if phrase:
            yield wake_audio.wake_pattern.features(phrase)
        if segment.data is None:
            segment.attempted = False


async def profiles_from_pipe():
    groups = {}
    for line in sys.stdin:
        voice, phrase, rate, encoded = line.strip().split("|")
        speech = np.frombuffer(base64.b64decode(encoded, validate=True), "<i2")
        examples, checks = groups.setdefault(voice, ([], {}))
        if phrase == "enroll":
            examples.append(speech)
        else:
            checks[phrase.rstrip("."), int(rate)] = speech.tobytes()

    profiles = []
    for voice, (examples, checks) in groups.items():
        if len(examples) != 20:
            raise ValueError("Expected ten examples of each phrase")
        for i, word in enumerate(WORDS):
            detector = await train(word, examples[10*i:10*i+10])
            row = dict(voice=voice, word=word, triggers=0, controls=0, recognized=0)
            profiles.append((detector, checks, row))
    if len(profiles) != 6:
        raise ValueError("Expected three German voices")
    return profiles


async def run(options):
    profiles = await profiles_from_pipe()
    segments = wake_audio.Segments()
    tail = b""
    samples = phrases = scored = 0
    pause = bytes(20 * SIZE)
    for number, pcm in enumerate(negative_clips(options), start=1):
        samples += len(pcm) // 2
        data = tail + pcm
        if number == 862:
            data += pause  # finish the last phrase without adding exposure time
        tail = data[len(data)//SIZE*SIZE:]
        for features in candidates(segments, data):
            phrases += 1
            if features is None:
                continue
            scored += 1
            for detector, _, row in profiles:
                if detector.score(features) <= detector.threshold:
                    row["triggers"] += 1
        if number % 50 == 0 or number == 862:
            # Clone the same live segment state. The original stream never
            # receives the added pauses or control words.
            for detector, checks, row in profiles:
                speed = (0, -1, 1)[row["controls"] % 3]
                control = checks[row["word"], speed]
                trial = copy.deepcopy(segments)
                list(candidates(trial, pause))
                hit = any(detector.score(q) <= detector.threshold for q in candidates(trial, control + pause))
                row["controls"] += 1
                row["recognized"] += int(hit)
    print(json.dumps(dict(clips=number, samples=samples, seconds=samples/RATE,
                          nonempty_candidates=phrases, feature_sets=scored,
                          profiles=[item[2] for item in profiles]), indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table", type=Path)
    parser.add_argument("audio", type=Path)
    asyncio.run(run(parser.parse_args()))
