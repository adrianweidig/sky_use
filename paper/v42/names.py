"""Replay the two-name experiment. No downloads, sound devices or desktop actions."""
import argparse
import asyncio
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from keywords import Source, last_speech, microphone, wake_audio, wake_store


def sessions(directory):
    """Optional independent experiment with three locally supplied upstream graphs."""
    import onnxruntime as rt

    expected = {
        "melspectrogram": (1087958, "ba2b0e0f8b7b875369a2c89cb13360ff53bac436f2895cced9f479fa65eb176f"),
        "embedding_model": (1326578, "70d164290c1d095d1d4ee149bc5e00543250a7316b59f31d056cff7bd3075c1f"),
        "hey_jarvis_v0.1": (1271370, "94a13cfe60075b132f6a472e7e462e8123ee70861bc3fb58434a73712ee0d2cb"),
    }
    options = rt.SessionOptions()
    options.inter_op_num_threads = options.intra_op_num_threads = 1

    def load(name, size, digest):
        with (directory / (name + ".onnx")).open("rb") as stream:
            raw = stream.read(size + 1)
        if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"Unexpected graph for {name}")
        session = rt.InferenceSession(raw, sess_options=options, providers=["CPUExecutionProvider"])
        input_tensor, = session.get_inputs()
        return lambda x: session.run(None, {input_tensor.name: x.astype(np.float32, copy=False)})[0]

    return tuple(load(name, *checks) for name, checks in expected.items())


def score_graphs(graphs, pcm):
    # Independent ONNX adapter. Frame format and normalization follow the
    # published openWakeWord v0.6.0 interface. No upstream wrapper or VAD.
    mel, embed, classify = graphs
    pcm = np.pad(pcm, (0, -len(pcm) % 1280)).astype("f")
    reference = last_speech(pcm)
    spectrogram = np.ones((76, 32), dtype="f")
    history = np.zeros((16, 96), dtype="f")
    first = None
    peak = 0.
    for i in range(0, len(pcm), 1280):
        window = pcm[max(0, i-480):i+1280]
        block = mel(window[None]).squeeze() * .1 + 2.
        spectrogram = np.concatenate((spectrogram, block))[-76:]
        vector = embed(spectrogram[None, :, :, None]).reshape(1, 96)
        history = np.concatenate((history[1:], vector))[-16:]
        score = classify(history[None]).item()
        if i+1280 < 48000:
            continue
        peak = max(peak, score)
        if first is None and score >= .5:
            first = (i+1280)//16 - reference
    return dict(hit=first is not None, peak=round(peak, 5), offset_ms=first)


async def train(word, examples):
    rng = np.random.default_rng(3491)
    packets = []
    for i, example in enumerate(examples):
        audio = np.pad(example.astype("f"), (rng.integers(3400,7100), 18000))
        noise = rng.normal(0, [10,34,72,18,53][i % 5], len(audio))
        packets.append(np.clip(audio + noise, -32768, 32767).astype("<i2").tobytes())
    with tempfile.TemporaryDirectory() as home:
        save = wake_store.save
        source = Source(packets)
        with patch.object(microphone, "pcm16", source.stream), patch.object(
                wake_store, "save", lambda name, bank: save(name, bank, root=Path(home))):
            state = await wake_audio._learn(SimpleNamespace(reason=""), lambda **r: None, word)
        if state != "learned" or not source.closed:
            raise RuntimeError(f"Training failed for {word}: {state}")
        return wake_audio.wake_pattern.Detector(wake_store.load(word, root=Path(home)))


def score_personal(detector, pcm):
    # Evaluate both cutoffs on identical candidate segments. Record the first
    # match under each rule. A match in a real listener closes the microphone.
    current, previous = None, None
    earlier = max(detector.threshold, .14)
    reference = last_speech(pcm.astype("f"))
    segments = wake_audio.Segments()
    raw = pcm.tobytes()
    for i in range(0, len(raw)-959, 960):
        utterance = segments.feed(raw[i:i+960], fast=True)
        if not utterance:
            continue
        score = detector.score(wake_audio.wake_pattern.features(utterance))
        delta = (i+960)//32 - reference
        if previous is None and score <= earlier:
            previous = delta
        if current is None and score <= detector.threshold:
            current = delta
            break
    return dict(hit=current is not None, previous_hit=previous is not None, offset_ms=current)


async def run(options):
    groups = {}
    for line in sys.stdin:
        voice, phrase, rate, encoded = line.strip().split("|")
        speech = np.frombuffer(base64.b64decode(encoded, validate=True), "<i2")
        examples, queries = groups.setdefault(voice, ([], []))
        if phrase == "enroll":
            examples.append(speech)
        else:
            queries.append((phrase, int(rate), speech))
    assert len(groups) == 4
    graphs = sessions(options.graphs) if options.graphs else None
    for voice, (examples, queries) in groups.items():
        assert len(queries) == (182 if options.stress else 36)
        if graphs:
            checks = {"hey_jarvis_v0.1": None}
        else:
            assert len(examples) == 20
            checks = {"Jarvis": await train("Jarvis", examples[:10]),
                      "Hey Jarvis": await train("Hey Jarvis", examples[10:])}
        for phrase, rate, speech in queries:
            if options.stress:
                padded = np.pad(speech, (10000+rate*21, 10000)).astype("f")
                noise = np.random.default_rng(180+rate).normal(0, 40 if abs(rate)<3 else 75, len(padded))
                pcm = np.clip(padded + noise, -32768, 32767).astype("<i2")
            else:
                pcm = np.pad(speech, (48000, 32000))
            for name, detector in checks.items():
                result = score_graphs(graphs, pcm) if graphs else score_personal(detector, pcm)
                print(json.dumps(dict(voice=voice, target=name, rate=rate, phrase=phrase, **result)))


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    mode = args.add_mutually_exclusive_group()
    mode.add_argument("--graphs", type=Path)
    mode.add_argument("--stress", action="store_true")
    asyncio.run(run(args.parse_args()))
