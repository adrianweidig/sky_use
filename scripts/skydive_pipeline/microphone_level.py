"""Explicit input checks. Only the wake phrase check buffers a short local sample."""
from __future__ import annotations

import asyncio
from contextlib import aclosing, closing, suppress
import errno
import math
import os
import sys
import threading
from time import monotonic
from types import SimpleNamespace

from . import live_voice, microphone, voice_guard
from .companion_live import Inbox


_RATE = 16000
_STARTUP = 4
_SECONDS = 5
_SAMPLES = _RATE * _SECONDS
_WINDOW = _RATE // 100
_FULL_SCALE = 32768 ** 2 * _WINDOW


class _Meter:
    """Measure 10 ms RMS windows independently of packet boundaries."""

    def __init__(self):
        self.samples = self.energy = self.level = 0
        self.loud = self.near_limit = 0
        self.signal = self.clipped = False

    def feed(self, pcm):
        if not pcm or len(pcm) % 2:
            raise ValueError("invalid PCM16")
        for value in memoryview(pcm).cast("h")[:_SAMPLES - self.samples]:
            self.near_limit = self.near_limit + 1 if abs(value) >= 32760 else 0
            if self.near_limit >= 3:
                self.clipped = True
            self.samples += 1
            self.energy += value * value
            if self.samples % _WINDOW == 0:
                db = 10 * math.log10(self.energy / _FULL_SCALE) if self.energy else -120
                self.energy = 0
                # Match Live's absolute floor and 90 ms onset without invoking a recognizer.
                self.loud = self.loud + 1 if db >= -45 else 0
                if self.loud >= 9:
                    self.signal = True
                # Peak RMS since the last update, from -60 dBFS to full scale.
                self.level = max(self.level, round((db + 60) * 100 / 60))

    def result(self):
        return "clipped" if self.clipped else "signal" if self.signal else "quiet"


async def _measure(inbox, emit, feed=None):
    if inbox.reason:
        return "stopped"
    meter = _Meter()
    deadline, last, report = monotonic() + _STARTUP, None, 0.
    async with aclosing(microphone.pcm16(_RATE)) as source:
        timer = asyncio.timeout(_STARTUP)
        try:
            async with timer:
                async for packet in source:
                    if inbox.reason:
                        return "stopped"
                    now = monotonic()
                    if now >= deadline:
                        break
                    if last is None:
                        deadline = now + _SECONDS
                        timer.reschedule(asyncio.get_running_loop().time() + _SECONDS)
                    last = now
                    before = meter.samples
                    meter.feed(packet)
                    if feed is not None:
                        # Preserve the input packet boundaries except at the five-second cap.
                        size = 2 * (meter.samples - before)
                        feed(packet[:size], partial=size < len(packet))
                    if now >= report:
                        emit(meter.level)
                        meter.level = 0
                        report = now + .09
                    if meter.samples == _SAMPLES:
                        return meter.result()
                else:
                    # The microphone is a continuous source. EOF means device loss.
                    return "unavailable"
        except TimeoutError:
            if not timer.expired():
                raise
        # A stalled source at the deadline is not a quiet microphone.
        if last is None or monotonic() - last > .5:
            return "unavailable"
        return meter.result()


async def _phrase(inbox, emit, word, stt, alternate, suggest):
    if inbox.reason:
        return "stopped"
    try:
        from freefall.audio import local_speech
        from freefall.audio.vad import EnergyVAD
        import skyuse_dictate as dictate

        if not local_speech.is_local(stt) or local_speech.problem(stt) or not local_speech.installed(stt):
            return "model"
        # This constructor reads only Live's language and spelling settings.
        # The local engine loads lazily on the first transcribe call.
        session = dictate.MicrophoneSession()
        recognizer = session.recognizer(stt)
        # Match skyuse_dictate.microphone with standby=True and no second turn.
        vad = EnergyVAD(rate=_RATE, hangover_ms=700, max_utterance_s=2 * dictate.MIC_SECONDS)
    except Exception:
        return "model"

    pcm = b""

    def collect(packet, *, partial):
        nonlocal vad, pcm
        if vad is None:
            return
        for event in vad.feed(packet, emit_speech=False):
            if event.kind == "start" and pcm:
                # Even an unfinished second phrase disqualifies this recording.
                # Keep metering to catch overload without retaining more speech.
                vad, pcm = None, b""
                return
            # Standby could not have ended a word inside a device packet.
            if event.kind == "end" and not partial:
                pcm = event.pcm

    result = await _measure(inbox, lambda level: emit(level=level), collect)
    if result != "signal":
        return result
    if inbox.reason:
        return "stopped"
    if not pcm:
        # Never flush a partial word at the recording deadline.
        return "missed"
    try:
        emit(stage="recognizing")
        if inbox.reason:
            return "stopped"
        async with asyncio.timeout(dictate.RECOGNITION_SECONDS):
            raw = await recognizer.transcribe(pcm, _RATE)
        if inbox.reason:
            return "stopped"
        text = dictate._transcript(raw, session.personal_words)
        heard = (live_voice.decode_heard(text, word, alternate=alternate) if alternate
                 else live_voice.decode_heard(text, word))
        if heard[0] == "wake":
            return "matched"
        if suggest is True and not alternate:
            candidate = live_voice.alternate_candidate(word, text)
            if isinstance(candidate, str) and candidate.isalpha() and not inbox.reason:
                emit(variant=candidate)
        return "missed"
    except (ImportError, FileNotFoundError, local_speech.LocalSpeechError):
        return "model"
    except Exception:
        return "failed"


async def _guarded(operation, stdio):
    inbox, loop = Inbox(), asyncio.get_running_loop()
    with voice_guard.stop_guard(inbox, 0):
        task = asyncio.create_task(operation(inbox))
        inbox.notify = lambda: loop.call_soon_threadsafe(task.cancel)
        try:
            if inbox.reason:
                # Esc or a locked desktop can precede registration of notify.
                return "stopped"
            if stdio:
                # Only cancellation is observed. No commands or task execution.
                try:
                    fd = sys.stdin.fileno()
                except (AttributeError, OSError, ValueError):
                    return "stopped"
                threading.Thread(target=inbox.read, args=(fd,),
                                 name="SkyUse input test stop", daemon=True).start()
            result = await task
        finally:
            inbox.detach()
            if not task.done():
                # The owner's input pipe may already be gone during startup.
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
    return "stopped" if inbox.reason else result


def _run_phrase(operation, stdio):
    # A running native decode cannot be interrupted by cancelling to_thread.
    # Close without waiting for the default executor so the isolated worker
    # can still report a timeout or Stop to its supervising Studio process.
    with closing(asyncio.new_event_loop()) as loop:
        task = loop.create_task(_guarded(operation, stdio))
        try:
            return loop.run_until_complete(task)
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    loop.run_until_complete(task)


def _check(device, key, operation, stdio, hear=None):
    names = ("SKYUSE_MIC_DEVICE", "SKYUSE_MIC_DEVICE_KEY")
    if hear is not None:
        names += ("FREEFALL_STT_LANGUAGE", "HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")
    previous = {name: os.environ.get(name) for name in names}
    try:
        opts = SimpleNamespace(mic=True, mic_device=device, mic_device_key=key)
        if hear is not None:
            opts.speech_language = hear
            os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        live_voice.configure(opts)
        with voice_guard.microphone_lease():
            if hear is not None:
                return _run_phrase(operation, stdio)
            return asyncio.run(_guarded(operation, stdio))
    except voice_guard.VoiceBusy:
        return "busy"
    except (KeyboardInterrupt, asyncio.CancelledError):
        return "stopped"
    except OSError as exc:
        return "busy" if exc.errno == errno.EBUSY else "unavailable"
    except Exception:
        # Device and driver exceptions can contain identifying information.
        return "unavailable"
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def check(device, key, emit, *, stdio=False):
    """Meter only. Do not initialize a recognizer or retain audio between packets."""
    return _check(device, key, lambda inbox: _measure(inbox, emit), stdio)


def check_phrase(device, key, emit, *, word, stt, hear, stdio=False, alternate="", suggest=False):
    """Test one wake phrase locally. A single spelling suggestion requires explicit opt-in."""
    from .studio_commands import BUNDLED_STT

    if stt not in BUNDLED_STT:
        return "model"
    if (not live_voice.valid_word(word) or not live_voice.valid_alternate(word, alternate)
            or hear not in ("auto", *live_voice.LANGS)):
        return "failed"
    return _check(device, key, lambda inbox: _phrase(inbox, emit, word, stt, alternate, suggest), stdio, hear)
