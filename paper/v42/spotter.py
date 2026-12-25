"""Offline English transducer comparison. No microphone or model downloads."""
import argparse
import base64
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cross_voice import COUNTS, waves
from german import negative_clips
from keywords import last_speech

# KWS GigaSpeech 3.3M, 2024-01-01. Supply the official directory locally.
VOCABULARY = "tokens.txt"
DIGESTS = {
    "encoder": "1e721676515bcd42a186979733981213c66c80db680e1cc582dfedf3be76e678",
    "decoder": "e40ff43297abe815e8898494c17e71bba2152d9d40fa3eb803f75d0f7533329a",
    "joiner": "eae9da0c7e1e6c6a3f4cc42d167899c388f6c6701b94cb96320e4f55df79624c",
    VOCABULARY: "fd2ded4050a55d2b1578870ba8697d02371980217806b7558bd0a5cc60f3ba53",
    "bpe.model": "c8a2a0129c4ab8e463164c142f82d25649661b122c8cd0b7aab5c9e80b90ad24",
}


def transducer(root, early):
    import sherpa_onnx
    import sentencepiece

    def checked(key):
        path = root / (key if "." in key else key + "-epoch-12-avg-2-chunk-16-left-64.int8.onnx")
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != DIGESTS[key]:
                raise ValueError(f"Incorrect {key}")
        return str(path)

    processor = sentencepiece.SentencePieceProcessor(model_file=checked("bpe.model"))
    pieces = processor.encode_as_pieces("JARVIS")
    with tempfile.TemporaryDirectory() as temp:
        keywords = Path(temp, "words.txt")
        keywords.write_text(" ".join(pieces) + " @target\n", encoding="utf8")
        return sherpa_onnx.KeywordSpotter(
            tokens=checked(VOCABULARY), encoder=checked("encoder"), decoder=checked("decoder"),
            joiner=checked("joiner"), keywords_file=str(keywords), num_threads=1,
            keywords_score=1.0, keywords_threshold=.25, num_trailing_blanks=0 if early else 1,
        )


def feed(model, stream, signal):
    for start in range(0, len(signal)-479, 480):
        stream.accept_waveform(16000, signal[start:start+480])
        while model.is_ready(stream):
            model.decode_stream(stream)
            if model.get_result(stream):
                model.reset_stream(stream)
                yield (start+480) // 16


def isolated(model, path):
    counts, matches = Counter(), Counter()
    offsets = []
    before = 0
    for label, pcm in waves(path):
        counts[label] += 1
        samples = np.pad(np.frombuffer(pcm, "<i2").astype("f"), (48000, 32000))
        start = np.flatnonzero(np.abs(samples) > 16)
        hit = next(feed(model, model.create_stream(), samples/32768), None)
        matches[label] += int(hit is not None)
        if hit is not None and label == "jarvis":
            if not len(start) or hit*16 < start[0]:
                before += 1
            else:
                offsets.append(hit - last_speech(samples))
    if counts != COUNTS:
        raise ValueError("Incomplete audio set")
    return dict(clips=counts, matches=matches, before_speech=before,
                median_offset_ms=float(np.median(offsets)) if offsets else None,
                p95_offset_ms=float(np.percentile(offsets, 95)) if offsets else None)


def prompts(model):
    results = {}
    for line in sys.stdin:
        voice, phrase, rate, encoded = line.strip().split("|")
        speech = np.frombuffer(base64.b64decode(encoded, validate=True), "<i2")
        samples = np.pad(speech.astype("f"), (48000, 32000))
        hit = next(feed(model, model.create_stream(), samples/32768), None)
        name = phrase if phrase in ("Jarvis.", "Hey Jarvis.") else "Other"
        row = results.setdefault(voice, {}).setdefault(name, dict(trials=0, matches=0))
        row["trials"] += 1
        row["matches"] += int(hit is not None)
    if len(results) != 4 or any(sum(row["trials"] for row in voice.values()) != 36 for voice in results.values()):
        raise ValueError("Incomplete prompt set")
    return dict(prompts=results)


def continuous(model, args):
    stream = model.create_stream()
    samples = detections = 0
    tail = b""
    for pcm in negative_clips(args):
        samples += len(pcm)//2
        data = tail + pcm
        tail = data[len(data)//960*960:]
        detections += sum(1 for _ in feed(model, stream, np.frombuffer(data, "<i2").astype("f")/32768))
    ending = np.frombuffer(tail + bytes(40*960), "<i2").astype("f")/32768
    detections += sum(1 for _ in feed(model, stream, ending))
    return dict(seconds=samples/16000, triggers=detections)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--table", type=Path)
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--synthetic", action="store_true")
    parser.add_argument("--early", action="store_true", help="Set num_trailing_blanks to zero")
    options = parser.parse_args()
    inputs = (options.archive, options.table, options.synthetic)
    if bool(options.table) != bool(options.audio) or sum(map(bool, inputs)) != 1:
        parser.error("Supply the keyword ZIP, the pair of German files or synthetic prompts")
    engine = transducer(options.model, options.early)
    start = perf_counter()
    if options.synthetic:
        result = prompts(engine)
    elif options.archive:
        result = isolated(engine, options.archive)
    else:
        result = continuous(engine, options)
    print(json.dumps(dict(**result, elapsed_s=round(perf_counter()-start, 3)), indent=2))
