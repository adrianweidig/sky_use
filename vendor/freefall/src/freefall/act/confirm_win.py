"""Single-use Windows console approvals using the existing listen-only input hook.

No clipboard, synthetic key press, window activation, or keyboard polling loop.
The prompt and the eventual dispatch must refer to the same foreground window.
"""

from __future__ import annotations

import asyncio
import time
from typing import Callable

F8, F9 = 0x77, 0x78
KEYS = (F8, F9)
_MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Control, Alt, left/right Win
_UNUSABLE = 0x02 | 0x10 | 0x20  # lower-integrity injection, injected input, Alt down


class KeyFilter:
    """A fresh, unmodified hardware down only. Other events are still takeovers."""

    def __init__(self, state: Callable[[int], int]):
        self.state = state
        self.held = {key for key in KEYS if state(key) & 0x8000}

    def fresh(self, key: int, flags: int, *, up: bool) -> bool:
        if flags & 0x12:  # an injected key-up must not re-arm a held key
            return False
        if up:
            self.held.discard(key)
            return False
        repeated = key in self.held
        self.held.add(key)
        return not (repeated or flags & _UNUSABLE or any(self.state(k) & 0x8000 for k in _MODIFIERS))


def foreground_target() -> tuple[int, int] | None:
    """Return only the window and process IDs. Do not retain titles or content."""
    from .focus import _win32

    try:
        w = _win32()
        hwnd = w.user32.GetForegroundWindow()
        if not hwnd or not w.user32.IsWindowVisible(hwnd) or w.user32.IsIconic(hwnd):
            return None
        pid = w.wintypes.DWORD()
        if not w.user32.GetWindowThreadProcessId(hwnd, w.ctypes.byref(pid)):
            return None
        if pid.value and w.user32.GetForegroundWindow() == hwnd:
            return int(hwnd), int(pid.value)
    except (AttributeError, OSError, ValueError):
        pass
    return None


class KeyPrompt:
    """Only the live Windows CLI owns one of these. The event loop serializes access."""

    def __init__(self):
        self.pending: asyncio.Future[bool] | None = None
        self.opened = self.deadline = 0.0
        self.approved: tuple[int, int] | None = None

    def answer(self, reason: str, key: int | None, at: float) -> bool:
        pending = self.pending
        if pending is None or pending.done():
            return False
        now = time.monotonic()
        valid = (
            reason == "user key_down"
            and key in KEYS
            and self.opened < at <= now < self.deadline
            and now - at <= 1.0
        )
        # Any intervening input closes this question. The brain still sees
        # and handles that takeover, including a queued key from an earlier prompt.
        pending.set_result(valid and key == F8)
        return valid

    async def ask(self, prompt: str, emit: Callable, stopped: Callable[[], bool], timeout: float) -> bool:
        self.approved = None
        target = foreground_target()
        if target is None or stopped() or self.pending is not None:
            return False
        emit(prompt)  # synchronous, flushed by Printer before the answer window opens
        self.opened = time.monotonic()
        self.deadline = self.opened + timeout
        self.pending = pending = asyncio.get_running_loop().create_future()
        try:
            while not stopped():
                remaining = self.deadline - time.monotonic()
                if remaining <= 0 or foreground_target() != target:
                    return False
                done, _ = await asyncio.wait((pending,), timeout=min(remaining, 0.1))
                if done:
                    if not pending.result() or stopped() or foreground_target() != target:
                        return False
                    self.approved = target
                    return True
            return False
        finally:
            self.pending = None
            pending.cancel()

    def still_in_front(self) -> bool:
        """Consume this approval once, immediately before dispatch."""
        target, self.approved = self.approved, None
        return target is None or foreground_target() == target
