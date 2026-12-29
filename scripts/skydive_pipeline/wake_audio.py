"""Local wake profiles, audio segmentation and optional wake verification."""
from __future__ import annotations

import asyncio
import hashlib
import os
import sys
from contextlib import aclosing

from . import live_voice, microphone, wake_pattern, wake_store
from .wake_pattern import QUICK_REPETITIONS, RATE, REPETITIONS, accepts

QUIET_MS = 120
_END_MS = 360


def selected_input():
    import sounddevice as sd
    choice = os.environ.get("SKYUSE_MIC_DEVICE")
    if choice is not None:
        index, key = int(choice), os.environ.get("SKYUSE_MIC_DEVICE_KEY")
    else:
        selected = microphone._quick_default()
        index, key = selected or (sd.default.device[0], None)
    info = sd.query_devices(index, "input")
    identity = microphone.input_key(info, sd.query_hostapis(info["hostapi"])["name"])
    if key is not None and key != identity:
        raise ValueError("device_changed")
    return index, identity, info["name"]


def device_folder(name):
    # Same physical microphone under MME / WASAPI. Device identity is still
    # independently checked by the capture code before opening every stream.
    group = hashlib.sha256(name.strip().casefold().encode("utf8")).hexdigest()[:20]
    return live_voice.settings_path().parent / "wake-devices" / group


def additional(word):
    if sys.platform != "win32":
        return None
    try:
        home = live_voice.settings_path().parent
        if not (home / "wake-devices").is_dir():
            return None
        device = device_folder(selected_input()[2])
        if (device / "wake-pattern.json").stat().st_mtime_ns <= (home / "wake-pattern.json").stat().st_mtime_ns:
            return None
        samples = wake_store.load(word, root=device)
        return wake_pattern.Detector(samples) if samples else None
    except Exception:
        return None  # optional, original profile remains available


def load(word, *, optional=False):
    bank = wake_store.load(word)
    if bank is None and optional:
        return None
    if bank is None:
        raise ValueError("invalid_wake_profile")
    detector = wake_pattern.Detector(bank)
    detector.device = additional(word)
    detector.short_name = short_name(word)
    return detector


def short_name(word):
    """A single short name provides little evidence from the sound alone."""
    return len(word.split()) == 1 and sum(c.isalnum() for c in word) <= 4


def speech_present(pcm):
    """Exclude impulses before closing the input. Count active 10 ms frames, not padding."""
    import numpy as np
    if not 6400 <= len(pcm) <= RATE * 2 * 4 or len(pcm) % 2:
        return False
    samples = np.frombuffer(pcm, "<i2").astype("f") / 32768
    frames = samples[:len(samples)//160*160].reshape(-1, 160)
    power = (frames**2).mean(axis=1)
    threshold = max(10**(-45/10), float(power.max()) * .001)
    # A click surrounded by a fan must not count the fan as speech. Estimate
    # the floor only if both margins agree and the event rises clearly above it.
    if len(power) >= 30:
        edges = np.concatenate((power[:6], power[-6:]))
        floor = float(np.median(edges))
        if (floor > 0 and edges.min() >= .4 * floor and edges.max() <= 2.5 * floor
                and power.max() >= 16 * floor):
            threshold = max(threshold, 4 * floor)
    return bool(np.count_nonzero(power > threshold) >= 12)


class Segments:
    """One bounded phrase. Never split sustained background speech at the buffer cap."""
    def __init__(self, *, verify=False):
        from freefall.audio.vad import EnergyVAD
        self.verify = verify
        # Keep Freefall's longer pauses for local recognition. The separate
        # low-latency, acoustic-only path retains its existing timing.
        self.vad = (EnergyVAD(rate=RATE, collect_pcm=False) if verify else
                    EnergyVAD(rate=RATE, start_ms=60, hangover_ms=_END_MS,
                              noise_escape_ms=450, collect_pcm=False))
        # Count actual PCM samples. Drivers can vary packet sizes within a turn.
        self.pre = bytearray()
        self.pre_bytes = RATE * 2 * 300 // 1000
        self.data = None
        self.silent = self.total = 0
        self.attempted = False

    def feed(self, chunk, *, fast):
        from freefall.audio.vad import rms_dbfs
        if not chunk or len(chunk) % 2 or len(chunk) > RATE // 5:
            raise ValueError("invalid_microphone_packet")
        events = self.vad.feed(chunk, emit_speech=False)
        if self.data is None:
            self.pre.extend(chunk)
            if len(self.pre) > self.pre_bytes:
                del self.pre[:-self.pre_bytes]
            if not any(event.kind == "start" for event in events):
                return None
            self.data, self.pre = self.pre, bytearray()
            self.total = len(self.data)
            self.silent = 0
            self.attempted = False
            return None
        self.total += len(chunk)
        if self.total <= RATE * 2 * 4:
            self.data.extend(chunk)
        # A steady sound above the initial floor can otherwise keep the first
        # segment open indefinitely. Test only its first full second. Never
        # slide the window through an ongoing utterance looking for a reset.
        if self.total - len(chunk) < RATE * 2 <= self.total and not self.attempted:
            from .wake_signal import steady_floor
            level = steady_floor(self.data[:RATE * 2])
            if level is not None:
                from . import audio_health
                self.vad.flush()
                self.vad.noise_db = max(self.vad.noise_db, level)
                # With a higher onset threshold a quiet initial consonant can
                # precede the first strong vowel. Preserve the noise margin
                # even if speech starts just as the first second ends.
                self.pre_bytes = RATE * 2 * 480 // 1000
                self.pre = self.data[-self.pre_bytes:]
                self.data = None
                self.total = self.silent = 0
                audio_health.mark("wake_steady_floor")
                return None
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
            if self.verify and self.total == len(data) and not speech_present(data):
                # Stay on this same input for the actual phrase after a short click.
                return None
        if trial and not self.attempted:
            self.attempted = True
            return bytes(data) if self.total == len(data) else b""
        return None


def _preference(word):
    from .live_voice import settings_path
    return settings_path().parent / "wake-checks" / (wake_store._digest(word) + ".json")


def hybrid_enabled(word):
    """Default to acoustic-only. Honor the existing single-phrase opt-in."""
    from . import voice_words
    from .live_voice import settings_path
    from .studio_launcher import _exists
    try:
        values, _ = voice_words._load(_preference(word))
        if values:
            return values == ("on",)
        legacy = settings_path().with_name("local-wake.txt")
        if not _exists(legacy) or legacy.stat().st_size > 256:
            return False
        return wake_store._digest(legacy.read_text(encoding="utf8").strip()) == wake_store._digest(word)
    except (OSError, ValueError, TypeError, RecursionError):
        return False


def set_hybrid(word, enabled):
    from . import voice_words
    if type(enabled) is not bool:
        raise ValueError("invalid_wake_preference")
    # Reuse the same bounded, atomic string-list format as the voice dictionary.
    voice_words._store(_preference(word), ("on" if enabled else "off",))


async def wait(detector, report, *, once=False, verify=None, mark=None, button=None):
    """Close capture before slow local inference to avoid stale buffered commands."""
    if verify is not None:
        while True:
            segment = Segments(verify=True)
            async with aclosing(microphone.pcm16(RATE)) as source:
                opening = True
                async for chunk in source:
                    if opening:
                        report("listening")
                        opening = False
                    if button is not None and button():
                        return True
                    pcm = segment.feed(chunk, fast=False)
                    if pcm is not None:
                        break
                else:
                    raise OSError("input_closed")
            if not pcm:
                mark("wake_overlong")
            else:
                sample, filtered = wake_pattern.analyze(pcm) if detector is not None else (None, False)
                if filtered:
                    mark("wake_filtered")
                hit = detector is not None and accepts(detector, sample, filtered=filtered)
                if hit:
                    mark("acoustic_match")
                elif detector is not None:
                    if not sample:
                        mark("wake_no_features")
                    else:
                        mark("wake_duration" if not .65 <= len(sample)/detector.length <= 1.5
                             else "wake_distance")
                if await verify(pcm, acoustic=hit):
                    return True
            if once:
                return False
            report("wake_missed")
    segment = Segments()
    opening = True
    async with aclosing(microphone.pcm16(RATE)) as source:
        async for chunk in source:
            if opening:
                report("listening")
                opening = False
            if button is not None and button():
                return True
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
                sample, _ = wake_pattern.analyze(pcm)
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
            examples = wake_pattern.training_bank(examples)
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
    hybrid = hybrid_enabled(word)
    try:
        detector = load(word, optional=True) if hybrid else load(word)
    except (ValueError, OSError):
        return "storage"
    try:
        if inbox.reason:
            return "stopped"
        async with asyncio.timeout(8):
            options = {}
            if hybrid:
                from .live_voice import load as preferences
                from .wake_decision import check_recording
                from . import studio_recognizer
                voice = preferences()
                primary = studio_recognizer.load() or "parakeet:v3"
                async def verify(pcm, *, acoustic):
                    if voice.word != word:
                        return False
                    from .wake_decision import transcribe
                    text = await transcribe(primary, pcm, voice.hear)
                    matched, _ = await check_recording(text, pcm, voice, lambda _: None,
                                                       primary=primary, acoustic=acoustic)
                    return matched
                options = dict(verify=verify, mark=lambda _: None)
            matched = await wait(detector, lambda _: emit(count=0), once=True, **options)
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
