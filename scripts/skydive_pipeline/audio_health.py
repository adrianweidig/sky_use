"""Pass fixed failure categories to the current Studio turn, on its event loop only."""
from contextlib import contextmanager, suppress
from contextvars import ContextVar


_sink = ContextVar("skyuse_audio_health", default=None)


@contextmanager
def reporting(sink):
    token = _sink.set(sink)
    try:
        yield
    finally:
        _sink.reset(token)


def mark(code):
    sink = _sink.get()
    if sink is not None:
        with suppress(Exception):
            sink(code)


def library_failure(error):
    return isinstance(error, ImportError) or (type(error) is KeyError and error.args == ("PATH",))
