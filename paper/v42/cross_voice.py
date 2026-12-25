"""Test whether fixed synthetic profiles match isolated words spoken by other voices."""
import argparse
import asyncio
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
from statistics import median
import sys
import wave
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from german import candidates, profiles_from_pipe, wake_audio
from names import score_graphs, sessions

# Picovoice/wake-word-benchmark, 84919190fb1891bf0936dcb577d9268e467f876f.
SHA = "6415d3c2cc9f815b3407b36b92c4eac4810b1c47e73ff7912755ce8e684d54d6"
COUNTS = {"computer": 411, "jarvis": 384, "smart mirror": 369, "snowboy": 401, "view glass": 399}


def waves(path):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != SHA:
            raise ValueError("Expected pinned keyword ZIP")
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            for info in archive.infolist():
                parts = info.filename.split("/")
                if len(parts) != 4 or parts[1] != "audio" or not parts[3].endswith(".wav"):
                    continue
                if parts[2] not in COUNTS or not 44 < info.file_size < 1_000_000:
                    raise ValueError("Unexpected entry")
                with wave.open(io.BytesIO(archive.read(info))) as audio:
                    if audio.getparams()[:3] != (1, 2, 16000):
                        raise ValueError("Expected mono PCM16")
                    yield parts[2], audio.readframes(audio.getnframes())


def independent(path, folder):
    """Compare the English Hey Jarvis classifier against the shorter utterance."""
    import numpy as np
    graphs = sessions(folder)
    counts, matches = Counter(), Counter()
    offsets = []
    for label, pcm in waves(path):
        counts[label] += 1
        samples = np.pad(np.frombuffer(pcm, "<i2"), (48000, 32000))
        hit = score_graphs(graphs, samples)
        matches[label] += int(hit["hit"])
        if label == "jarvis" and hit["hit"]:
            offsets.append(hit["offset_ms"])
    if counts != COUNTS:
        raise ValueError("Incomplete audio set")
    print(json.dumps(dict(clips=counts, classifier="hey_jarvis_v0.1",
                          threshold=.5, matches=matches,
                          median_offset_ms=median(offsets) if offsets else None), indent=2))


async def main(path):
    profiles = await profiles_from_pipe()
    rows = [dict(voice=data["voice"], word=data["word"], matches=Counter()) for _, _, data in profiles]
    counts = Counter()
    pause = bytes(20 * 960)
    for label, pcm in waves(path):
        counts[label] += 1
        features = [f for f in candidates(wake_audio.Segments(), pause + pcm + pause) if f is not None]
        for (detector, _, _), row in zip(profiles, rows):
            row["matches"][label] += int(any(detector.score(f) <= detector.threshold for f in features))
    if counts != COUNTS:
        raise ValueError("Incomplete audio set")
    print(json.dumps(dict(clips=counts, profiles=rows), indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--graphs", type=Path)
    options = parser.parse_args()
    if options.graphs:
        independent(options.archive, options.graphs)
    else:
        asyncio.run(main(options.archive))
