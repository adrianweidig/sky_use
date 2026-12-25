"""Replay the three public synthetic phrases. No hardware input or audio output."""
from __future__ import annotations

import base64
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src")]
os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")

import skyuse_dictate as dictate
from skydive_pipeline import live_voice, microphone_level as meter, voice_words
from skydive_pipeline.studio_commands import BUNDLED_STT
from skydive_pipeline.studio_meter import Levels

NAME = "Jarvis"  # Synthetic test stimulus. It is not a product default.


def trial(model, raw):
    if not (6000 < len(raw) <= 148000 and len(raw) % 2 == 0) or raw.startswith(b"RIFF"):
        raise ValueError("Expected 16 kHz signed 16-bit mono samples.")
    samples = (bytes(12000) + raw).ljust(160000, b"\0")
    closed, intents = [], []
    original = live_voice.decode_heard

    async def packets(rate):
        assert rate == 16000
        try:
            for i in range(0, len(samples), 960):
                yield samples[i:i+960]
        finally:
            closed.append(True)

    def classify(text, name, **options):
        if not closed or name != NAME:
            raise RuntimeError("Unexpected recognition state.")
        decision = original(text, name, **options)
        intents.append(decision[0])
        return decision

    def emit(**event):
        print(json.dumps(event))

    def no_device(*_):
        return contextlib.nullcontext()

    start = time.monotonic()
    with (patch.object(meter.microphone, "pcm16", packets),
          patch.object(meter.voice_guard, "stop_guard", no_device),
          patch.object(meter.voice_guard, "microphone_lease", no_device),
          patch.object(voice_words, "read", return_value=()),
          patch.object(dictate, "speech_settings", return_value=("de", ())),
          patch.object(live_voice, "decode_heard", classify),
          contextlib.redirect_stdout(io.StringIO()) as events):
        result = meter.check_phrase(None, None, emit, word=NAME, stt=model,
                                    hear="de", alternate="", suggest=True)
        emit(result=result)
    parser = Levels(wake=True, suggest_for=NAME)
    parser.feed(events.getvalue())
    outcome = parser.finish(0 if result in ("matched", "missed", "quiet", "clipped") else 1)
    if not closed or len(intents) != 1 or outcome not in ("matched", "missed"):
        raise RuntimeError("Incomplete trial. Check the local model and synthetic input.")
    return dict(result=outcome, intent=intents[0], variant_offered=bool(parser.variant),
                elapsed_ms=round((time.monotonic() - start) * 1000))


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in BUNDLED_STT:
        raise SystemExit("Pass one installed speech model from Studio.")
    rows = []
    for line in sys.stdin:
        if line.strip():
            if len(rows) == 3 or len(line) > 210000:
                raise SystemExit("Unexpected trial input.")
            rows.append(trial(sys.argv[1], base64.b64decode(line.strip(), validate=True)))
    if len(rows) != 3:
        raise SystemExit("Expected three synthetic inputs.")
    print(json.dumps({"model": sys.argv[1], "responses": rows}))
