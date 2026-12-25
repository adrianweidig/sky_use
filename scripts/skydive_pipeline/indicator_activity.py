"""Bounded animation and placement for click-through Windows status layers."""
from __future__ import annotations

import math
from functools import lru_cache

from PIL import Image, ImageDraw

# The read-only list uses no desktop lease, task text or capture permission.
LIST_SECONDS = 1.65
SLOT_LIMIT = 12
_INPUT = frozenset({"move", "follow", "click", "double", "right", "wheel", "drag",
                    "type", "key", "hold", "control", "focus"})
_PHASES = 16


def activity(key, now, foreground, theme, cursor=False):
    """The pulse means a live process, never an assertion of a new frame."""
    entering = foreground and (cursor or key in _INPUT)
    hz = 10 if entering else 6 if foreground else 4
    return ("pink" if entering else theme), int(now * hz) % _PHASES


def placement(screen, size, slot, cursor=None):
    """Center the first badge, then reserve separate lanes on the same display."""
    left, top, width, height = screen
    w, h = size
    half = max(0, min(2, (width - w) // (2 * w)))
    row, col = divmod(slot, 1 + 2 * half)
    lane = (col + 1) // 2 * (1 if col % 2 else -1)
    x = left + (width - w) // 2 + lane * w
    y = top + min(row * h, max(0, height - h))
    if cursor:
        a, b, sprite = cursor
        if x < a + sprite.width and a < x + w and y < b + sprite.height and b < y + h:
            # Stay in this lane so other agents can keep their top row.
            if y + 2 * h + sprite.height <= top + height:
                y += h + sprite.height
            else:
                y = max(top, y - h - sprite.height)
    return x, y


class Slot:
    """One anonymous position per visible badge. Never owns an input lock."""

    def __init__(self, reserve, release):
        self.reserve, self.release = reserve, release
        self.screen = self.handle = None
        self.index = 0
        self.retry = 0.

    def choose(self, screen, now):
        if screen != self.screen:
            self.close()
            self.screen = screen
        if not self.handle or (self.index and now >= self.retry):
            self.retry = now + 1
            for index in range(self.index if self.handle else SLOT_LIMIT):
                handle = self.reserve(screen, index)
                if handle:
                    if self.handle:
                        self.release(self.handle)
                    self.index, self.handle = index, handle
                    break
            if not self.handle:
                raise RuntimeError("Kein freier Platz für die SkyUse-Anzeige.")
        return self.index

    def close(self):
        if self.handle:
            self.release(self.handle)
        self.index, self.screen, self.handle = 0, None, None


@lru_cache(maxsize=64)
def _ribbon(width, height, phase, foreground, observer):
    """Animate only a narrow, cached light trace beneath the status text."""
    # The tip turns gently at both ends. Subpixel sampling keeps the line
    # stable on fractional DPI settings and prevents end-point flicker.
    scale = 3
    w, h = width * scale, height * scale
    light = Image.new("RGBA", (w, 1))
    center = .5 - .38 * math.cos(2 * math.pi * phase / _PHASES)
    pixels = light.load()
    for x in range(w):
        p = (x + .5) / w
        intensity = math.exp(-((p - center) / .145) ** 2)
        rgb = ((83 + round(104 * intensity), 175 + round(65 * intensity), 255) if observer
               else (251, 83 + round(104 * intensity), 164 + round(64 * intensity)))
        pixels[x, 0] = (*rgb, round((74 + 177 * intensity) * (1 if foreground else .76)))
    light = light.resize((w, h), Image.Resampling.NEAREST)
    mask = Image.new("L", (w, h))
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=h / 2, fill=255)
    light = Image.composite(light, Image.new("RGBA", (w, h)), mask)
    return light.resize((width, height), Image.Resampling.LANCZOS)


def animate(plate, phase, foreground, observer=False):
    """Reuse the static type and icon, leaving all cached artwork immutable."""
    z = plate.width / 250
    ribbon = _ribbon(round(89 * z), max(2, round(2.2 * z)), phase, foreground, observer)
    result = plate.copy()
    result.alpha_composite(ribbon, (round(97 * z), round(34 * z)))
    return result
