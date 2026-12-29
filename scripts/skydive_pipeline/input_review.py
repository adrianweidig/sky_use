"""Interrupt one reviewed input, without taking over the host's session."""
from contextlib import contextmanager
from contextvars import ContextVar
import threading

_current = ContextVar("skyuse_review", default=None)


def check(seconds=0.):
    """Stop before a sample, or before starting a route that cannot finish in time."""
    review = _current.get()
    if review is not None:
        review(seconds)


def active():
    return _current.get() is not None


class Stop:
    """One bridge, one owner. Only set() can be called from another thread."""
    def __init__(self):
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._signal = None

    def is_set(self):
        return self._event.is_set()

    def wait(self, seconds):
        return self._event.wait(seconds)

    def set(self):
        with self._lock:
            self._event.set()
            if self._signal:
                kernel, handle = self._signal
                if not kernel.SetEvent(handle):
                    raise RuntimeError("local_cancellation_failed")

    @contextmanager
    def scope(self, clock, deadline, current):
        if active():
            raise ValueError("nested_input_review")
        def verify(seconds):
            if self.is_set() or not current():
                raise ValueError("stopped")
            if clock() + seconds >= deadline:
                raise ValueError("expired_picture")
        verify(0)
        first = _current.set(verify)
        second = _stop.set(self)
        try:
            yield
        finally:
            _stop.reset(second)
            _current.reset(first)

    @contextmanager
    def _windows(self, kernel):
        # This handle is unnamed. Only the synchronous DLL call can use it.
        with self._lock:
            check()
            if self._signal is not None:
                raise ValueError("nested_input_review")
            handle = kernel.CreateEventW(None, True, False, None)
            if type(handle) is not int or not handle:
                raise RuntimeError("local_cancellation_unavailable")
            self._signal = kernel, handle
        try:
            yield handle
        finally:
            with self._lock:
                self._signal = None
                kernel.CloseHandle(handle)


_stop = ContextVar("skyuse_review_stop", default=None)


def cancel_handle(kernel):
    stop = _stop.get()
    if stop is None:
        raise ValueError("missing_input_review")
    return stop._windows(kernel)
