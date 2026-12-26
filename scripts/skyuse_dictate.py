"""Local dictation to editable text. No planner, capture, input or task dispatch."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import aclosing, contextmanager
from contextvars import ContextVar
from io import BytesIO
import json
import os
from pathlib import Path
import signal
import sys
from time import monotonic
import tomllib
import wave

from skydive_pipeline import voice_words
from skydive_pipeline.microphone import mono, pcm16
from skydive_pipeline.studio_commands import BUNDLED_STT

FILE_SECONDS = 30
MIC_SECONDS = 20
QUIET_SECONDS = 3
WARM_SECONDS = 2
RECOGNITION_SECONDS = 30
MAX_BYTES = 12 * 1024 * 1024
_mic_status = ContextVar("microphone_status", default=(None, None))


class DictationError(Exception):
    """Only fixed error codes may cross the process boundary."""


class MicrophoneSession:
    """Keep the selected local recognizer across utterances, never audio or drafts."""

    def __init__(self):
        self._active = False
        self._selection = self._recognizer = None
        self.worker = None
        self.personal_words = ()
        self.wait_start: int | None = None
        self.standby = False
        self._wait_until = None

    def recognizer(self, stt):
        from freefall.audio import local_speech

        if self._selection is not None and self._selection != stt:
            raise DictationError("dictation_model")
        if self._recognizer is None:
            language, words = speech_settings()
            try:
                self.personal_words = voice_words.read()
            except ValueError:
                # The editor reports invalid storage. Existing local dictation
                # remains usable, without repairing or disclosing the file.
                self.personal_words = ()
            self._recognizer = local_speech.LocalTranscription(stt, language, custom_words=words)
            self._selection = stt
        return self._recognizer


@contextmanager
def microphone_status(callback, *, session=None):
    """Report only fixed stages, on the listening task's event loop."""
    if session is not None:
        if session._active:
            raise DictationError("dictation_microphone")
        wait = session.wait_start
        if wait is not None and (type(wait) is not int or not 3 <= wait <= 30):
            raise DictationError("dictation_microphone")
        # Include recognizer setup and device-opening time in the Live start window.
        session._wait_until = monotonic() + (wait if wait is not None else MIC_SECONDS)
        session._active = True
    token = _mic_status.set((callback, session))
    try:
        yield
    finally:
        _mic_status.reset(token)
        if session is not None:
            session._active = False
            session.wait_start = session._wait_until = None
            session.standby = False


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
        pcm = mono(pcm)
    return pcm, rate


def _transcript(raw, personal_words):
    """Keep Freefall's configured vocabulary intact, even when both lists are full."""
    from freefall.audio.utterance import clean_transcript
    from freefall.audio.vocab import canonical_spelling

    text = clean_transcript(raw)
    if personal_words and text and len(text) <= 1024:
        # A local spelling chosen in Studio wins over a different capitalization.
        return canonical_spelling(text, personal_words)
    return text


class _DraftRecognition:
    """Prepare a local hint or finish a question during an observer's end pause.

    A callback always requires separate full recognition. With no callback
    only a confirmed, complete reader question can leave the audio pipeline.
    """

    def __init__(self, recognizer, callback, personal_words):
        from freefall.audio.early import EarlyTranscriber

        self.early = EarlyTranscriber(recognizer, rate=16000, first_only=True)
        self.callback = callback
        self.confirmed = None
        if callback is None:
            # Leave normal word gaps alone. Keep the 850 ms final VAD gate.
            self.early.pause_ms = 500
        self.personal_words = personal_words
        self.raw = None
        self.started = False

    def discard(self):
        if self.raw is not None:
            self.raw = None
            self.callback(None)

    async def feed(self, chunk, events, vad):
        from freefall.audio.utterance import is_stop

        ending = any(e.kind == "end" for e in events)
        if not self.started:
            if ending or not any(e.kind == "start" for e in events):
                return
            self.started = True
            chunk = vad.utterance()  # VAD onset and its pre-roll, once
        self.early.feed(chunk, vad.utterance)
        raw = self.early.peek()
        if self.callback is None:
            # No provisional result can reach the screen or a planner.
            # take() checks even a final partial packet for further sound.
            if (ending and isinstance(raw, str) and 0 < len(raw) <= 1024
                    and raw.isprintable() and not is_stop(raw) and await self.early.take() == raw):
                from skydive_pipeline.live_questions import is_question, lookup
                if lookup(raw) and is_question(raw):
                    self.confirmed = raw
            return
        if self.raw is not None:
            # take() checks the trailing partial window too. Never wait for
            # an unfinished model here or use a partial as the final result.
            if raw != self.raw or (ending and await self.early.take() != self.raw):
                self.discard()
        elif raw and not ending:
            text = _transcript(raw, self.personal_words)
            if text and text.isprintable() and len(text) <= 1024 and not is_stop(text):
                self.raw = raw
                self.callback(text)


async def microphone(*, draft=None):
    from freefall.audio.vad import EnergyVAD

    rate = 16000
    report, session = _mic_status.get()
    live = session is not None
    # In the visible listener, keep one input open across long silences. VAD
    # retains only its short pre-roll. The device watchdog and Stop stay live.
    waiting = live and session.standby is True and session.wait_start is None
    wait = session.wait_start if live and session.wait_start is not None else MIC_SECONDS
    deadline = session._wait_until if live else monotonic() + MIC_SECONDS
    sample_limit = rate * wait
    # VAD reports the same "end" for natural silence and its own forced cutoff.
    # Keep that cutoff beyond our strict sample limit, including its pre-roll.
    vad = EnergyVAD(rate=rate, hangover_ms=700 if waiting else 850,
                    max_utterance_s=wait + MIC_SECONDS if live else MIC_SECONDS)
    if report:
        report("opening")
    samples = 0
    speaking = False
    try:
        # Stop on the first complete utterance and close before final recognition.
        remaining = None if waiting else deadline - monotonic()
        if remaining is not None and remaining <= 0:
            raise TimeoutError
        async with asyncio.timeout(remaining) as timer, aclosing(pcm16(rate)) as source:
            async for chunk in source:
                # Bound buffered PCM as well as wall time. A backlog must
                # never turn a forced VAD cutoff into a complete request.
                before = samples
                samples += len(chunk) // 2
                now = monotonic()
                if (not waiting or speaking) and (samples >= sample_limit or now >= deadline):
                    raise TimeoutError
                events = vad.feed(chunk, emit_speech=False)
                if not speaking:
                    if report and not before and chunk:
                        report("listening")
                    if any(e.kind == "start" for e in events):
                        speaking = True
                        if live:
                            # A late start still gets a full speech window. A one-shot
                            # dictation always retains its original overall deadline.
                            deadline = now + MIC_SECONDS
                            sample_limit = samples + rate * MIC_SECONDS
                            timer.reschedule(asyncio.get_running_loop().time() + MIC_SECONDS)
                        if report:
                            report("speech")
                    elif report and before < QUIET_SECONDS * rate <= samples:
                        report("quiet")
                if draft is not None:
                    await draft.feed(chunk, events, vad)
                for event in events:
                    if event.kind == "end":
                        return event.pcm, rate
    except TimeoutError:
        raise DictationError("dictation_timeout") from None
    except Exception:
        raise DictationError("dictation_microphone") from None
    # EOF on a continuous microphone stream indicates device loss.
    raise DictationError("dictation_microphone")


async def transcribe(stt, file=None, *, on_partial=None, reader_question=False):
    from freefall.audio import local_speech
    from freefall.audio.utterance import heard_speech, is_stop

    if stt not in BUNDLED_STT or not local_speech.is_local(stt) or local_speech.problem(stt):
        raise DictationError("dictation_model")
    report, session = _mic_status.get() if file is None else (None, None)
    session = session or MicrophoneSession()
    recognizer = session.recognizer(stt)
    draft = None
    overlap = (reader_question is True and stt == "parakeet:v3" and on_partial is None
               and session.wait_start is not None and not session.standby)
    if file is None and (on_partial is not None or overlap):
        draft = _DraftRecognition(recognizer, on_partial, session.personal_words)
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
    if report:
        report("transcribing")
        # The provider loads lazily on the first sentence. A slow model can
        # also take this long to decode, so report progress without guessing.
        loading = asyncio.get_running_loop().call_later(WARM_SECONDS, report, "warming")
    try:
        async with asyncio.timeout(RECOGNITION_SECONDS if file is None else None):
            raw = draft.confirmed if overlap and draft is not None else None
            if raw is None and session.worker is not None:
                # Spelling preferences remain in the session. Only this
                # completed utterance and its language hint cross the pipe.
                from freefall.audio.vocab import canonical_spelling
                decoded = await session.worker.transcribe(stt, pcm, rate, recognizer.language_hint)
                raw = canonical_spelling(decoded, recognizer.custom_words)
            elif raw is None:
                raw = await recognizer.transcribe(pcm, rate)
    except Exception:
        raise DictationError("dictation_failed") from None
    finally:
        if report:
            loading.cancel()
    if draft is not None and draft.raw != raw:
        draft.discard()  # compare before punctuation, spacing or tag cleanup
    text = _transcript(raw, session.personal_words)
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
