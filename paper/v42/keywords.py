"""Short speech rehearsal. No microphone, speaker, network, STT or desktop."""
import asyncio
import base64
import json
from pathlib import Path
import sys
import tempfile
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
from skydive_pipeline import wake_audio, wake_store, local_speech_output, microphone
from skydive_pipeline.live_voice import Voice

RATE = 16000
SIZE = 960  # bytes per 30 ms packet


def last_speech(samples):
    # Use the clean input as the reference clock, before adding synthetic noise.
    power = (samples[:len(samples)//160*160].reshape(-1, 160) ** 2).mean(axis=1)
    return int(np.flatnonzero(power > (32768 * 10**(-45/20)) ** 2)[-1] + 1) * 10


class Source:
    def __init__(self, chunks):
        self.payload = b"".join(chunks)
        self.received = 0
        self.closed = False

    async def stream(self, rate):
        assert rate == RATE
        try:
            for start in range(0, len(self.payload) - SIZE + 1, SIZE):
                self.received += 30
                self.sent_at = perf_counter()
                yield self.payload[start:start + SIZE]
        finally:
            self.closed = True


class Finished(Exception):
    pass


class Sink:
    def __init__(self, *, samplerate, callback, finished_callback, **kwargs):
        self.rate, self.write, self.stop = samplerate, callback, finished_callback

    def start(self):
        # No device time. Inspect the first PCM sample above the fixed threshold.
        pos = 0
        while pos < self.rate * 10:
            block = bytearray(1024)
            last = False
            try:
                self.write(block, 512, None, SimpleNamespace(output_underflow=False))
            except Finished:
                last = True
            signal = np.flatnonzero(np.abs(np.frombuffer(block, "<i2").astype("i")) > 32)
            if signal.size and not onset:
                onset.extend((perf_counter(), (pos + int(signal[0])) * 1000 / self.rate))
            if last:
                self.stop()
                return
            pos += 512
        raise AssertionError("reply length")

    def close(self):
        pass


onset = []


async def run(voice, word):
    rng = np.random.default_rng(3491)
    rows, examples = [], []
    for line in sys.stdin:
        tag, speed, encoded = line.strip().split("|")
        speech = np.frombuffer(base64.b64decode(encoded, validate=True), "<i2").astype("f")
        if tag in {"standalone", "greeting", "combined"}:
            speech = np.pad(speech, (6000, RATE * 5 - len(speech) - 6000))
            rows.append((tag, int(speed), 0, speech.astype("<i2").tobytes(), last_speech(speech)))
            continue
        speech = np.pad(speech, (rng.integers(3400, 7100), 18000))
        noise = [10, 34, 72, 18, 53][(len(rows) + len(examples)) % 5]
        pcm = np.clip(speech + rng.normal(0, noise, len(speech)), -32768, 32767).astype("<i2").tobytes()
        if tag == "enroll":
            examples.append(pcm)
        else:
            rows.append((tag, int(speed), noise, pcm, last_speech(speech)))
    reference = [row[0] for row in rows] == ["standalone", "greeting", "combined"]
    assert len(examples) == 10 and (reference or len(rows) == 46)
    progress = []
    with tempfile.TemporaryDirectory() as root:
        save = wake_store.save
        source = Source(examples)
        with patch.object(microphone, "pcm16", source.stream), patch.object(
                wake_store, "save", lambda key, data: save(key, data, root=Path(root))):
            state = await wake_audio._learn(SimpleNamespace(reason=""), lambda **r: progress.append(r), word)
        assert source.closed
        if state != "learned":
            return dict(voice=voice, word=word, state=state, progress=progress)
        detector = wake_audio.wake_pattern.Detector(wake_store.load(word, root=Path(root)))
    if reference:
        checks = {}
        for tag, _, _, pcm, _ in rows:
            source = Source([pcm])
            with patch.object(microphone, "pcm16", source.stream):
                checks[tag] = await wake_audio.wait(detector, lambda _: None, once=True)
            assert source.closed
        return dict(voice=voice, word=word, state=state, kept=len(detector.templates), checks=checks)
    config = Voice(word=word, name="Microsoft Hedda Desktop - German", language="de", answer="Ja, Sir.")
    sink = SimpleNamespace(RawOutputStream=Sink, CallbackStop=Finished, CallbackAbort=RuntimeError)
    results = []
    with patch.dict(sys.modules, {"sounddevice": sink}):
        clock = perf_counter()
        reply = await local_speech_output.prepare_reply(config.answer, config, "de")
        prep = round(1000 * (perf_counter() - clock), 2)
        assert reply is not None
        for tag, speed, noise, pcm, last in rows:
            source = Source([pcm])
            with patch.object(microphone, "pcm16", source.stream):
                try:
                    yes = await wake_audio.wait(detector, lambda _: None)
                except OSError as exc:
                    if str(exc) != "input_closed":
                        raise
                    yes = False
            assert source.closed
            result = dict(kind=tag, rate=speed, noise_sd=noise, hit=yes)
            if yes:
                decision = 1000 * (perf_counter() - source.sent_at)
                onset.clear()
                assert await local_speech_output.play_reply(reply)
                sent, lead = onset
                result.update(gap_ms=source.received-last, match_ms=round(decision, 3),
                              output_ms=round(1000*(sent-source.sent_at)-decision, 3),
                              pcm_lead_ms=round(lead, 3),
                              response_ms=round(source.received-last+1000*(sent-source.sent_at)+lead, 3))
            results.append(result)
    return dict(voice=voice, word=word, state=state, prepare_ms=prep, trials=results)


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run(*sys.argv[1:])), allow_nan=False, separators=(",", ":")))
