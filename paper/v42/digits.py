"""Same-speaker keyword check on FSDD audio. Supply its ZIP locally. No extraction."""
import argparse
from collections import Counter
import io
import json
from pathlib import Path
import re
import sys
import wave
import zipfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from skydive_pipeline.wake_audio import Segments
from skydive_pipeline.wake_pattern import Detector, features

REVISION = "26eb9aaf76e81b692f806f9140c2d2777410d7a1"
PREFIX = f"free-spoken-digit-dataset-{REVISION}/recordings/"


def index(archive):
    items = {}
    for entry in archive.infolist():
        if not entry.filename.startswith(PREFIX) or not entry.filename.endswith(".wav"):
            continue
        key = re.fullmatch(r"(\d)_([A-Za-z0-9]+)_(\d+)\.wav", entry.filename[len(PREFIX):])
        if not key or not 1 <= entry.file_size <= 262144:
            raise ValueError("unexpected archive entry")
        label, speaker, pair = key.groups()
        items[(speaker, int(label), int(pair))] = entry
    if len(items) != 3000 or len({k[0] for k in items}) != 6:
        raise ValueError("wrong archive")
    return items


def candidates(raw, *, fast):
    with wave.open(io.BytesIO(raw)) as w:
        if w.getparams()[:3] != (1, 2, 8000):
            raise ValueError("expected 8 kHz mono PCM16")
        samples = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype("f")
    # Interpolate 8 kHz mono to the detector's 16 kHz, without gain correction.
    mono = np.interp(np.arange(2*len(samples))*.5, np.arange(len(samples)), samples)
    pcm = np.pad(mono, (7200, 9600)).astype("<i2").tobytes()
    segment = Segments()
    result = []
    for pos in range(0, len(pcm)-959, 960):
        utterance = segment.feed(pcm[pos:pos+960], fast=fast)
        if utterance is not None and (sample := features(utterance)):
            result.append(sample)
    return result


def trials(archive, held_out):
    entries = index(archive)
    for speaker in sorted({k[0] for k in entries}):
        queries = {}
        for digit in range(10):
            for i in held_out:
                queries[digit, i] = candidates(archive.read(entries[speaker,digit,i]), fast=True)
        for word in range(10):
            examples = []
            for i in range(5,25):
                matches = candidates(archive.read(entries[speaker,word,i]), fast=False)
                if len(matches) == 1:
                    examples.append(matches[0])
                if len(examples) == 10:
                    break
            yield word, examples, queries


def measure(path, dev, additional=False):
    rows = [Counter() for _ in range(10)]
    start = 30 if additional else 25 if dev else 0
    split = "additional" if additional else "development" if dev else "test"
    with zipfile.ZipFile(path) as archive:
        for word, examples, queries in trials(archive, range(start, start+5)):
            row = rows[word]
            if len(examples) < 10:
                row["too_few"] += 1
                continue
            try:
                detector = Detector(examples)
            except ValueError:
                row["inconsistent"] += 1
                continue
            row["enrolled"] += 1
            for (digit, _), samples in queries.items():
                hit = any(detector.score(s) <= detector.threshold for s in samples)
                if digit == word:
                    row["hit" if hit else "miss"] += 1
                else:
                    row["false" if hit else "ignored"] += 1
    return dict(revision=REVISION, split=split, by_digit=rows,
                totals=sum(rows, Counter()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--development", action="store_true")
    group.add_argument("--additional", action="store_true")
    args = parser.parse_args()
    print(json.dumps(measure(args.archive, args.development, args.additional), allow_nan=False, indent=2))
