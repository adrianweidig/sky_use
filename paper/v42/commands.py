"""Replay a post-greeting command with the production VAD, local STT and intent parser.

Run commands.ps1 with a German synthesis voice. No microphone, speaker, task executor,
personal dictionary or remote transcription service participates.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
from pathlib import Path
import re
import sys
import time
from unittest.mock import patch

import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "vendor/freefall/src")]
os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")

import skyuse_dictate as dictate
from skydive_pipeline import live_voice, voice_words

PROMPTS = json.loads((HERE / "commands.json").read_bytes())
VOCAB = voice_words.validate(["Outlook", "GitHub", "PowerPoint", "SQLite", "JavaScript"])
MODEL = "parakeet:v3"


def tokens(s):
    return re.findall(r"\w+", s.casefold())


def end_ms(raw):
    samples = np.frombuffer(raw, "<i2").astype("f")
    power = (samples[:len(samples)//160*160].reshape(-1, 160) ** 2).mean(axis=1)
    return int(np.flatnonzero(power > (32768 * 10**(-45/20)) ** 2)[-1]+1)*10


async def run(voice, recordings, preload):
    session = dictate.MicrophoneSession()
    original = dictate._transcript
    out = []
    if preload:
        from freefall.audio import local_speech
        local_speech.preload(MODEL)
    for (prompt, term), raw in zip(PROMPTS[:1] if preload else PROMPTS, recordings, strict=True):
        if not (4000 < len(raw) < 19*32000) or len(raw) % 2:
            raise ValueError("Expected 16 kHz mono PCM.")
        frames = bytes(11520) + raw + bytes(48000)
        end = 360 + end_ms(raw)
        marks, plain = {}, []

        def observe(stage):
            marks[stage] = time.perf_counter()

        def compare(value, vocab):
            plain.append(original(value, ()))
            return original(value, vocab)

        async def packets(rate):
            if rate != 16000:
                raise RuntimeError("Unexpected capture rate.")
            observe("start")
            try:
                for pos in range(0, len(frames)-959, 960):
                    target = marks["start"]+(pos+960)/32000
                    await asyncio.sleep(max(0, target-time.perf_counter()))
                    yield frames[pos:pos+960]
            finally:
                observe("closed")

        session.wait_start = 12
        with (patch.object(dictate, "pcm16", packets),
              patch.object(dictate, "_transcript", compare),
              patch.object(voice_words, "read", return_value=VOCAB),
              patch.object(dictate, "speech_settings", return_value=("de", ())),
              dictate.microphone_status(observe, session=session)):
            try:
                heard = await dictate.transcribe(MODEL)
            except dictate.DictationError as e:
                if str(e) != "dictation_cancelled":
                    raise
                intent, task, heard = "stop", "", ""
            else:
                intent, task = live_voice.decode_heard(heard, "Jarvis", armed=True)
            observe("done")
        if len(plain) != 1 or marks["closed"] > marks["transcribing"]:
            raise RuntimeError("Unexpected transcription order.")
        finish = marks["start"] + end/1000
        out.append(dict(intent=intent, raw=plain[0], interpreted=task,
                        same_words=tokens(prompt)==tokens(task),
                        spelling_before=term in plain[0], spelling_after=term in heard,
                        last_speech_ms=end-360,
                        close_ms=round(1000*(marks["closed"]-finish), 2),
                        stt_ms=round(1000*(marks["done"]-marks["transcribing"]), 2),
                        ready_ms=round(1000*(marks["done"]-finish), 2)))
    return {"voice": voice, "model": MODEL, "spellings": VOCAB, "rows": out}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("voice", choices=("Microsoft Stefan", "Microsoft Katja", "Microsoft Hedda Desktop"))
    parser.add_argument("--preload-first", action="store_true")
    args = parser.parse_args()
    data = [base64.b64decode(line.strip(), validate=True) for line in sys.stdin if line.strip()]
    if len(data) != (1 if args.preload_first else len(PROMPTS)):
        raise SystemExit("Expected one recording per synthetic prompt.")
    print(json.dumps(asyncio.run(run(args.voice, data, args.preload_first))))
