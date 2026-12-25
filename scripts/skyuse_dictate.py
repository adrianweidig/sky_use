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
import tomllib
import wave

from skydive_pipeline.studio_commands import BUNDLED_STT

FILE_SECONDS = 30
MIC_SECONDS = 20
MAX_BYTES = 12 * 1024 * 1024


class DictationError(Exception):
    """Only fixed error codes may cross the process boundary."""


def speech_settings():
    """Only language and spelling hints from the user's own Freefall profile."""
    from freefall.audio.stt import normalize_language
    from freefall.audio.vocab import normalize_words
    from freefall.config import MAX_CONFIG_BYTES

    path = Path.home() / ".config" / "freefall" / "config.toml"
    try:
        settings = {}
        if path.is_file():
            with path.open("rb") as stream:
                data = stream.read(MAX_CONFIG_BYTES + 1)
            if len(data) > MAX_CONFIG_BYTES:
                raise ValueError
            settings = {k.replace("-", "_"): v for k, v in tomllib.loads(data.decode("utf-8-sig")).items()}
        # Respect the same two explicit environment overrides as Freefall.
        # Never load a client's provider, a config from the working directory,
        # an executable or a remote transcription endpoint.
        language = os.environ.get("FREEFALL_STT_LANGUAGE", settings.get("stt_language", ""))
        words = settings.get("stt_custom_words", ())
        if "FREEFALL_STT_CUSTOM_WORDS" in os.environ:
            words = [s.strip() for s in os.environ["FREEFALL_STT_CUSTOM_WORDS"].split(",") if s.strip()]
        if not isinstance(language, str):
            raise ValueError
        return normalize_language(language), normalize_words(words)
    except (OSError, ValueError, RecursionError):
        raise DictationError("dictation_model") from None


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


class _DraftRecognition:
    """Offer one local hint, always followed by an independent full recognition."""

    def __init__(self, recognizer, callback):
        from freefall.audio.early import EarlyTranscriber

        self.early = EarlyTranscriber(recognizer, rate=16000, first_only=True)
        self.callback = callback
        self.raw = None
        self.started = False

    def discard(self):
        if self.raw is not None:
            self.raw = None
            self.callback(None)

    async def feed(self, chunk, events, vad):
        from freefall.audio.utterance import clean_transcript, is_stop

        ending = any(e.kind == "end" for e in events)
        if not self.started:
            if ending or not any(e.kind == "start" for e in events):
                return
            self.started = True
            chunk = vad.utterance()  # VAD onset and its pre-roll, once
        self.early.feed(chunk, vad.utterance)
        raw = self.early.peek()
        if self.raw is not None:
            # take() checks the trailing partial window too. Never wait for
            # an unfinished model here or use a partial as the final result.
            if raw != self.raw or (ending and await self.early.take() != self.raw):
                self.discard()
        elif raw and not ending:
            text = clean_transcript(raw)
            if text and text.isprintable() and len(text) <= 1024 and not is_stop(text):
                self.raw = raw
                self.callback(text)


async def microphone(*, draft=None):
    from freefall.audio.sources import mic_chunks
    from freefall.audio.vad import EnergyVAD

    rate = 16000
    vad = EnergyVAD(rate=rate, hangover_ms=850, max_utterance_s=MIC_SECONDS)
    try:
        # Stop on the first complete utterance and close before final recognition.
        async with asyncio.timeout(MIC_SECONDS), aclosing(mic_chunks(rate=rate)) as source:
            async for chunk, _ in source:
                events = vad.feed(chunk, emit_speech=False)
                if draft is not None:
                    await draft.feed(chunk, events, vad)
                for event in events:
                    if event.kind == "end":
                        return event.pcm, rate
    except TimeoutError:
        pass
    except Exception as exc:
        raise DictationError("dictation_microphone") from exc
    raise DictationError("dictation_timeout")


async def transcribe(stt, file=None, *, on_partial=None):
    from freefall.audio import local_speech
    from freefall.audio.utterance import clean_transcript, heard_speech, is_stop

    if stt not in BUNDLED_STT or not local_speech.is_local(stt) or local_speech.problem(stt):
        raise DictationError("dictation_model")
    language, words = speech_settings()
    recognizer = local_speech.LocalTranscription(stt, language, custom_words=words)
    draft = None
    if file is None and on_partial is not None:
        draft = _DraftRecognition(recognizer, on_partial)
        try:
            pcm, rate = await microphone(draft=draft)
        finally:
            draft.early.cancel()
    elif file is None:
        pcm, rate = await microphone()
    else:
        pcm, rate = wav_input(file)
    if not heard_speech(pcm, rate):
        raise DictationError("dictation_empty")
    raw = await recognizer.transcribe(pcm, rate)
    if draft is not None and draft.raw != raw:
        draft.discard()  # compare before punctuation, spacing or tag cleanup
    text = clean_transcript(raw)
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
