"""Short, explicitly requested PCM16 level check. Keep only counters between packets."""
from __future__ import annotations

import asyncio
from contextlib import aclosing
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


async def _measure(inbox, emit):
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
                    meter.feed(packet)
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


async def _guarded(emit, stdio):
    inbox, loop = Inbox(), asyncio.get_running_loop()
    with voice_guard.stop_guard(inbox, 0):
        task = asyncio.create_task(_measure(inbox, emit))
        inbox.notify = lambda: loop.call_soon_threadsafe(task.cancel)
        try:
            if stdio:
                # Only cancellation is observed. No commands or task execution.
                threading.Thread(target=inbox.read, args=(sys.stdin.fileno(),),
                                 name="SkyUse input test stop", daemon=True).start()
            result = await task
        finally:
            inbox.detach()
    return "stopped" if inbox.reason else result


def check(device, key, emit, *, stdio=False):
    """Use exactly the same selection and exclusive lease as local listening."""
    previous = {name: os.environ.get(name) for name in ("SKYUSE_MIC_DEVICE", "SKYUSE_MIC_DEVICE_KEY")}
    try:
        live_voice.configure(SimpleNamespace(mic=True, mic_device=device, mic_device_key=key))
        with voice_guard.microphone_lease():
            return asyncio.run(_guarded(emit, stdio))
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
