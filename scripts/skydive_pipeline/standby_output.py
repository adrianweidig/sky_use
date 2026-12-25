"""A silent, shared Windows stream scoped to one opt-in wake and its reply."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import sys
import threading
from time import monotonic

from . import speech_cache


class Unavailable(Exception):
    """The expected spoken cue cannot be delivered on this device."""


class _Ready:
    def __init__(self):
        self.loop = asyncio.get_running_loop()
        self.stable = asyncio.Event()
        self.trigger = threading.Event()
        self.last = monotonic()
        self.count = 0
        self.notified = False
        self.worker = None

    def idle(self, underflow):
        """Called only by the output callback. The first two buffers may be prefill."""
        now = monotonic()
        if underflow or now - self.last > .070:
            self.count = 0
        self.last = now
        self.count += 1
        if self.count < 4:
            return True
        if not self.notified:
            self.notified = True
            with suppress(RuntimeError):
                self.loop.call_soon_threadsafe(self.stable.set)
        return not self.trigger.is_set()

    async def guard(self, factory, *args):
        """A disconnected output cancels and closes the microphone too."""
        if self.worker.done():
            raise Unavailable
        task = asyncio.create_task(factory(*args))
        try:
            done, _ = await asyncio.wait((task, self.worker), return_when=asyncio.FIRST_COMPLETED)
            if self.worker in done:
                raise Unavailable
            return task.result()
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def play(self):
        if self.trigger.is_set() or self.worker.done():
            return False
        self.trigger.set()
        return await self.worker is True


@asynccontextmanager
async def ready(reply, exclusive, limit):
    if sys.platform != "win32" or type(reply) is not speech_cache.Reply:
        yield reply
        return

    handle = _Ready()

    def run(cancelled):
        return speech_cache.play(reply, cancelled, limit, standby=handle)

    # Waiting for the word has its own user-controlled lifetime. Only the
    # device opening and the reply have short deadlines.
    worker = handle.worker = asyncio.create_task(exclusive(run, standby=True))
    try:
        try:
            async with asyncio.timeout(4):
                await handle.guard(handle.stable.wait)
        except Unavailable:
            if worker.result() is None:  # no matching shared route
                yield reply
                return
            raise
        except TimeoutError:
            raise Unavailable from None
        yield handle
    finally:
        if not worker.done():
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)


async def listen_with_reply(handle, factory, *args):
    if type(handle) is _Ready:
        return await handle.guard(factory, *args)
    return await factory(*args)
