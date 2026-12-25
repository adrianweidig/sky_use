"""Render standard SkyUse phrases in memory. No microphone, sound playback or network."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
import platform
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from skydive_pipeline import __version__, live_speech, live_voice
from skydive_pipeline import local_speech_output, neural_catalog as catalog
from skydive_pipeline import neural_pack, neural_speech


async def check(*, include_results=False, sample=None):
    """Use only the package's built-in strings. Allow local review of individual synthetic cues."""
    if not neural_pack.installed():
        raise SystemExit("Set up the optional local AI voices first. See docs/voices.md.")
    import numpy as np
    import onnxruntime as ort

    languages = sorted(code for code in live_voice.REPLY_LANGS if catalog.supported(code))
    table = neural_speech._index(neural_pack.directory())
    rows, skipped = [], []
    for code in languages:
        for key, message in live_speech._MESSAGES.items():
            try:
                neural_speech._ids(table, message[code], code)
            except ValueError:
                skipped.append([code, key])
    if skipped:
        raise ValueError(f"Unrepresentable responses: {skipped}")
    for code in languages:
        for name, slot in catalog.NAMES.items():
            voice = live_voice.Voice(name=name, language=code)
            phrases = {"wake": voice.acknowledgment("en")}
            if include_results and slot == "M5":
                phrases.update({key: message[code] for key, message in live_speech._MESSAGES.items()})
            for key, phrase in phrases.items():
                start = time.perf_counter()
                reply = await local_speech_output.prepare_reply(phrase, voice, "en")
                elapsed = (time.perf_counter() - start) * 1000
                if reply is None or reply.rate != 44100 or len(reply.pcm) % 2:
                    raise ValueError(f"No valid PCM: {code} {slot} {key}")
                data = np.frombuffer(reply.pcm, "<i2").astype(np.int32)
                peak = int(np.abs(data).max())
                if not 32 < peak < 32767 or not .03 < data.size/reply.rate <= 25:
                    raise ValueError(f"Invalid signal: {code} {slot} {key}")
                if sample is not None and key == "wake":
                    sample(code, slot, phrase, reply)
                rows.append(dict(language=code, preset=slot, phrase=key, synthesis_ms=round(elapsed, 2),
                                 audio_ms=round(1000*data.size/reply.rate, 2), peak=peak))
    warm = [r["synthesis_ms"] for r in rows[1:] if r["phrase"] == "wake"]
    return dict(skyuse=__version__, revision=catalog.REVISION, platform=platform.system(),
                architecture=platform.machine(), python=platform.python_version(), onnxruntime=ort.__version__,
                numpy=np.__version__, languages=len(languages), presets=len(catalog.NAMES),
                acknowledgments=1 + len(warm), additional_phrases=len(rows) - len(warm) - 1,
                warm_median_ms=round(statistics.median(warm), 2), generated_by_ai=True, rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="Also render all fixed status messages with Noah.")
    print(json.dumps(asyncio.run(check(include_results=parser.parse_args().full)), indent=2))
