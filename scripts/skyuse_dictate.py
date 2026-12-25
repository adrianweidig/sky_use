"""Local dictation to editable text. No planner, capture, input or task dispatch."""
from __future__ import annotations

import argparse
from array import array
import asyncio
from contextlib import aclosing
from io import BytesIO
import json
import os
from pathlib import Path
import signal
import sys
import wave

from skydive_pipeline.studio_commands import BUNDLED_STT

FILE_SECONDS = 30
MIC_SECONDS = 20
MAX_BYTES = 12 * 1024 * 1024


class DictationError(Exception):
    """Only fixed error codes may cross the process boundary."""


def wav_input(file):
    # Bound both the file and the declared PCM size before reading the frames.
    try:
        path = Path(file).expanduser()
        if path.suffix.casefold() != ".wav" or not path.is_file() or path.stat().st_size > MAX_BYTES:
            raise DictationError("dictation_wav")
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise DictationError("dictation_wav")
        with wave.open(BytesIO(raw), "rb") as source:
            rate, frames, channels = source.getframerate(), source.getnframes(), source.getnchannels()
            if (source.getsampwidth() != 2 or channels not in (1, 2) or not 8000 <= rate <= 96000
                    or not 0 < frames <= rate * FILE_SECONDS):
                raise DictationError("dictation_wav")
            pcm = source.readframes(frames + 1)
            if len(pcm) != frames * channels * 2:
                raise DictationError("dictation_wav")
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        raise DictationError("dictation_wav") from exc
    if channels == 2:
        stereo = array("h")
        stereo.frombytes(pcm)
        pcm = array("h", ((l + r) // 2 for l, r in zip(stereo[::2], stereo[1::2]))).tobytes()
    return pcm, rate


async def microphone():
    from freefall.audio.sources import mic_chunks
    from freefall.audio.vad import EnergyVAD

    rate = 16000
    vad = EnergyVAD(rate=rate, hangover_ms=850, max_utterance_s=MIC_SECONDS)
    try:
        # Stop on the first complete utterance and close the microphone before inference.
        async with asyncio.timeout(MIC_SECONDS), aclosing(mic_chunks(rate=rate)) as source:
            async for chunk, _ in source:
                for event in vad.feed(chunk, emit_speech=False):
                    if event.kind == "end":
                        return event.pcm, rate
    except TimeoutError:
        pass
    except Exception as exc:
        raise DictationError("dictation_microphone") from exc
    raise DictationError("dictation_timeout")


async def transcribe(stt, file=None):
    from freefall.audio import local_speech
    from freefall.audio.utterance import clean_transcript, heard_speech, is_stop

    if stt not in BUNDLED_STT or not local_speech.is_local(stt) or local_speech.problem(stt):
        raise DictationError("dictation_model")
    if file is None:
        pcm, rate = await microphone()
    else:
        pcm, rate = wav_input(file)
    if not heard_speech(pcm, rate):
        raise DictationError("dictation_empty")
    text = clean_transcript(await local_speech.LocalTranscription(stt).transcribe(pcm, rate))
    if not text or not text.isprintable() or len(text) > 1024:
        raise DictationError("dictation_empty")
    if is_stop(text):
        raise DictationError("dictation_cancelled")
    return text


def main(args=None):
    p = argparse.ArgumentParser(prog="skyuse dictate", description=__doc__, allow_abbrev=False)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--voice", action="store_true", help="Take one utterance, up to 20 seconds, from the microphone.")
    source.add_argument("--voice-file", type=Path, help="Local 16-bit PCM WAV, mono or stereo, up to 30 seconds.")
    p.add_argument("--stt", choices=BUNDLED_STT, default="parakeet:v3", help="Existing local model only.")
    opts = p.parse_args(args)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        text = asyncio.run(transcribe(opts.stt, opts.voice_file))
    except (KeyboardInterrupt, asyncio.CancelledError):
        error = "dictation_cancelled"
    except DictationError as exc:
        error = str(exc)
    except Exception:
        error = "dictation_failed"
    else:
        print(json.dumps({"text": text, "applied": 0}, ensure_ascii=False))
        return 0
    print(json.dumps({"error": error, "applied": 0}))
    return 2


if __name__ == "__main__":
    sys.exit(main())
