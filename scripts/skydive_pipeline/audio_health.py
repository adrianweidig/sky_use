"""Pass fixed failure categories to the current Studio turn, on its event loop only."""
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from time import monotonic


_sink = ContextVar("skyuse_audio_health", default=None)


@contextmanager
def reporting(sink):
    # The detector and output may run in sibling asyncio tasks. They share
    # one timestamp for this turn, never for a different session.
    token = _sink.set((sink, []) if sink is not None else None)
    try:
        yield
    finally:
        _sink.reset(token)


def mark(code):
    current = _sink.get()
    if current is not None:
        sink, matches = current
        if code == "acoustic_match":
            matches[:] = [monotonic()]
        with suppress(Exception):
            sink(code)


def playback_started(stamp):
    """Time to the first submitted reply buffer, excluding silent standby."""
    current = _sink.get()
    if current is None or not current[1] or stamp is None:
        return
    delay = stamp - current[1].pop()
    if delay < 0:
        return
    mark("ack_within_250ms" if delay <= .25 else "ack_within_500ms" if delay <= .5
         else "ack_within_1s" if delay <= 1 else "ack_over_1s")


def library_failure(error):
    return isinstance(error, ImportError) or (type(error) is KeyError and error.args == ("PATH",))
