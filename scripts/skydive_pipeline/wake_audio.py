"""Short local examples and a two-turn binary wake gate. No dictation in standby."""
from __future__ import annotations

import asyncio
from collections import deque
from contextlib import aclosing

from . import microphone, wake_pattern, wake_store
from .wake_pattern import QUICK_REPETITIONS, RATE, REPETITIONS

QUIET_MS = 120
_END_MS = 360


def load(word):
    bank = wake_store.load(word)
    if bank is None:
        raise ValueError("invalid_wake_profile")
    return wake_pattern.Detector(bank)


class Segments:
    """One bounded phrase. Never split sustained background speech at the buffer cap."""
    def __init__(self):
        from freefall.audio.vad import EnergyVAD
        self.vad = EnergyVAD(rate=RATE, start_ms=60, hangover_ms=_END_MS,
                             noise_escape_ms=450, collect_pcm=False)
        self.pre = deque(maxlen=10)
        self.data = None
        self.silent = self.total = 0
        self.attempted = False

    def feed(self, chunk, *, fast):
        from freefall.audio.vad import rms_dbfs
        if not chunk or len(chunk) % 2 or len(chunk) > RATE // 5:
            raise ValueError("invalid_microphone_packet")
        events = self.vad.feed(chunk, emit_speech=False)
        if self.data is None:
            self.pre.append(chunk)
            if not any(event.kind == "start" for event in events):
                return None
            self.data = bytearray(b"".join(self.pre))
            self.pre.clear()
            self.total = len(self.data)
            self.silent = 0
            self.attempted = False
            return None
        self.total += len(chunk)
        if self.total <= RATE * 2 * 4:
            self.data.extend(chunk)
        if rms_dbfs(chunk) <= max(self.vad.min_db, self.vad.noise_db + self.vad.margin_db):
            self.silent += len(chunk) // 2
        else:
            self.silent = 0
            self.attempted = False
        end = any(event.kind == "end" for event in events)
        # Try once at a short pause. On a miss keep the same phrase open
        # through a natural syllable gap. Reject an overlong utterance in full.
        trial = end or (fast and self.silent * 1000 >= RATE * QUIET_MS)
        data = self.data
        if end:
            self.data = None
        if trial and not self.attempted:
            self.attempted = True
            return bytes(data) if self.total == len(data) else b""
        return None


async def wait(detector, report, *, once=False):
    """Keep the same device open across misses. A hit closes it before returning."""
    segment = Segments()
    opening = True
    async with aclosing(microphone.pcm16(RATE)) as source:
        async for chunk in source:
            if opening:
                report("listening")
                opening = False
            pcm = segment.feed(chunk, fast=True)
            if pcm is not None:
                if pcm and detector.matches(pcm):
                    from . import audio_health
                    audio_health.mark("acoustic_match")
                    return True
                if once and segment.data is None:
                    return False
            if segment.data is None and segment.attempted:
                if once:
                    return False
                report("wake_missed")
                segment.attempted = False
    raise OSError("input_closed")


async def _learn(inbox, emit, word):
    if inbox.reason:
        return "stopped"
    examples = []
    validated = False
    segment = Segments()
    ready = False
    remaining = 90 * RATE * 2
    try:
        # Import before opening. Preparing the FFT must never lose a device packet.
        wake_pattern._basis()
        if inbox.reason:
            return "stopped"
        async with asyncio.timeout(90), aclosing(microphone.pcm16(RATE)) as source:
            async for chunk in source:
                if inbox.reason:
                    return "stopped"
                remaining -= len(chunk)
                if remaining < 0:
                    return "incomplete"
                if not ready:
                    emit(count=0)
                    ready = True
                pcm = segment.feed(chunk, fast=False)
                if pcm is None:
                    continue
                sample = wake_pattern.features(pcm)
                if sample is None:
                    emit(retry=len(examples))
                else:
                    examples.append(sample)
                    emit(count=len(examples))
                    if len(examples) == QUICK_REPETITIONS and all(len(e) >= 20 for e in examples):
                        try:
                            wake_pattern.Detector(examples)
                        except ValueError:
                            pass  # Keep listening for the full ten-example bank.
                        else:
                            validated = True
                            break
                    if len(examples) == QUICK_REPETITIONS:
                        emit(more=QUICK_REPETITIONS)
                    if len(examples) == REPETITIONS:
                        break
    except TimeoutError:
        return "incomplete"
    if not validated and len(examples) != REPETITIONS:
        return "unavailable"
    try:
        if not validated:
            wake_pattern.Detector(examples)
    except ValueError:
        return "inconsistent"
    await asyncio.sleep(0)
    if inbox.reason:
        return "stopped"
    try:
        wake_store.save(word, examples)
    except (ValueError, OSError):
        return "storage"
    return "learned"


async def _test(inbox, emit, word):
    if inbox.reason:
        return "stopped"
    try:
        detector = load(word)
    except (ValueError, OSError):
        return "storage"
    try:
        if inbox.reason:
            return "stopped"
        async with asyncio.timeout(8):
            matched = await wait(detector, lambda _: emit(count=0), once=True)
    except TimeoutError:
        return "quiet"
    return "matched" if matched else "missed"


def run(device, key, emit, *, word, learn=False, stdio=False):
    from .live_voice import valid_word
    from .microphone_level import _check

    if not valid_word(word):
        return "failed"
    operation = _learn if learn else _test
    with microphone.quick_capture():
        return _check(device, key, lambda inbox: operation(inbox, emit, word), stdio)
