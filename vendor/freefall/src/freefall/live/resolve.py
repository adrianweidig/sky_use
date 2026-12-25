"""Resolve a spoken target ("the search field", "the second result") to a point.

Order, cheapest first:
1. the accessibility tree from the client (zero model cost, a few ms);
2. a grounding model on the newest frame (configurable: Gemini computer use,
   any vision model through a provider spec, or a local MLX/LM Studio server
   through `openai-compatible:` / `lmstudio:`).

The live model never sends raw coordinates it is unsure of: it names the
target and this module finds it.
"""

from __future__ import annotations

import asyncio
import math
import time
import unicodedata
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..capture.ring import FrameRing
from ..commands import Command, element_name, parse_line
from ..elements import ElementStore, ElementTable
from ..providers.base import Message
from ..types import Frame

TEXT_ROLES = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox", "AXSecureTextField"}
BUTTON_ROLES = {
    "AXButton",
    "AXMenuButton",
    "AXPopUpButton",
    "AXLink",
    "AXCheckBox",
    "AXRadioButton",
    "AXTab",
    "AXMenuItem",
}
ROLE_WORDS: dict[str, set[str]] = {
    "field": TEXT_ROLES,
    "box": TEXT_ROLES,
    "input": TEXT_ROLES,
    "textbox": TEXT_ROLES,
    "searchbox": TEXT_ROLES,
    "bar": TEXT_ROLES,
    "button": BUTTON_ROLES,
    "password": {"AXSecureTextField"},
    "link": {"AXLink"},
    "checkbox": {"AXCheckBox"},
    "tab": {"AXTab", "AXRadioButton"},
    "menu": {"AXMenuItem", "AXMenuButton", "AXPopUpButton", "AXMenuBarItem"},
    "schaltfläche": BUTTON_ROLES,
    "feld": TEXT_ROLES,
    "eingabefeld": TEXT_ROLES,
    "row": {"AXRow"},
}
# Native UIA and AT-SPI clients use shorter names than the macOS AX client.
SHORT_ROLES = {
    "button": "AXButton",
    "field": "AXTextField",
    "edit": "AXTextField",
    "textfield": "AXTextField",
    "password": "AXSecureTextField",
    "password text": "AXSecureTextField",
    "link": "AXLink",
    "tab": "AXTab",
    "menuitem": "AXMenuItem",
    "cell": "AXCell",
    "row": "AXRow",
    "checkbox": "AXCheckBox",
    "radio": "AXRadioButton",
    "combobox": "AXComboBox",
    "slider": "AXSlider",
    "text": "AXStaticText",
    "image": "AXImage",
}
ORDINALS = {
    "first": 1,
    "1st": 1,
    "second": 2,
    "2nd": 2,
    "third": 3,
    "3rd": 3,
    "fourth": 4,
    "4th": 4,
    "fifth": 5,
    "5th": 5,
    "sixth": 6,
    "6th": 6,
    "seventh": 7,
    "7th": 7,
    "eighth": 8,
    "8th": 8,
    "ninth": 9,
    "9th": 9,
    "tenth": 10,
    "10th": 10,
    "last": -1,
}
STOP = {
    "the",
    "a",
    "an",
    "on",
    "in",
    "of",
    "to",
    "at",
    "for",
    "please",
    "that",
    "this",
    "it",
    "one",
    "item",
    "element",
    "named",
    "called",
    "labeled",
    "with",
    "list",
    "page",
    "screen",
    "window",
    "click",
    "open",
    "press",
    "tap",
}
INTERACTIVE = (
    TEXT_ROLES | BUTTON_ROLES | {"AXCell", "AXRow", "AXMenuBarItem", "AXDisclosureTriangle", "AXImage", "AXStaticText"}
)


def words(text: str) -> list[str]:
    out = []
    text = unicodedata.normalize("NFC", text.casefold())
    start = 0
    for i, ch in enumerate(text + " "):
        if ch.isalnum() or (i > start and unicodedata.category(ch).startswith("M")):
            continue
        if i > start:
            w = text[start:i]
            plural = w not in STOP and w.isascii() and len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "is", "us"))
            out.append(w[:-1] if plural else w)
        start = i + 1
    return out


def role_of(c: dict) -> str:
    raw = c.get("role", "")
    return SHORT_ROLES.get(raw.lower(), raw) if isinstance(raw, str) else ""


def _usable(c: object, frame: Frame | None = None) -> bool:
    """Only finite, on-screen rectangles can support an input decision."""
    if not isinstance(c, dict) or not isinstance(c.get("role", ""), str):
        return False
    if c.get("enabled") is False or c.get("hidden") is True:
        return False
    if not all(type(c.get(k)) in (int, float) and abs(c[k]) < 2**31 for k in ("x", "y", "w", "h")):
        return False
    if c["w"] <= 0 or c["h"] <= 0:
        return False
    x, y = c["x"] + c["w"] / 2, c["y"] + c["h"] / 2
    return x >= 0 and y >= 0 and (frame is None or x < frame.width and y < frame.height)


def _identity(c: dict) -> tuple:
    return role_of(c), element_name(c), str(c.get("id") or ""), c.get("layer", "")


def _distinct(candidates: list, frame: Frame | None = None) -> list[dict]:
    # Some UIA providers emit identical children twice. Do not double-count
    # one physical control in an ordinal or treat it as two choices.
    seen = set()
    result = []
    for c in candidates:
        if not _usable(c, frame):
            continue
        key = (role_of(c), element_name(c), bool(c.get("layer")), c["x"], c["y"], c["w"], c["h"])
        if key not in seen:
            result.append(c)
            seen.add(key)
    return result


@dataclass
class Found:
    x: int
    y: int
    label: str
    via: str  # "ax" | "grounder:<name>"
    ms: float
    score: float = 1.0
    role: str = ""
    target: str = ""
    identity: tuple = ()

    def as_dict(self) -> dict[str, Any]:
        return {"x": self.x, "y": self.y, "label": self.label, "via": self.via, "ms": round(self.ms, 1)}


def candidate_text(c: dict) -> str:
    keys = ("title", "label", "placeholder", "help")
    visible = " ".join(v for k in keys if isinstance(v := c.get(k), str) and v.strip())
    if visible:
        return visible
    if role_of(c) == "AXStaticText" and isinstance(c.get("value"), str):
        return c["value"]
    return element_name(c)


def describe(c: dict) -> str:
    name = element_name(c) or candidate_text(c)
    return f"{role_of(c)} {name[:160]!r}".strip()


def score_candidate(target_words: list[str], roles: set[str] | None, c: dict) -> float:
    if not _usable(c):
        return 0.0
    role = role_of(c)
    if roles and role not in roles:
        return 0.0
    cw = set(words(candidate_text(c)))
    if any(w.isdecimal() and w not in cw for w in target_words):
        return 0.0
    if not target_words:
        s = 0.6 if roles else 0.0
    else:
        hit = sum(w in cw for w in target_words)
        if not hit or (c.get("role") in SHORT_ROLES and hit != len(target_words)):
            return 0.0
        s = hit / len(target_words)
    if roles:
        s = s + 0.3
    if role == "AXStaticText":
        s *= 0.8
    elif role not in INTERACTIVE:
        s *= 0.6
    return min(s, 1.0)


def match_ax(
    target: str, candidates: list[dict], threshold: float = 0.5, *, strict: bool = False
) -> tuple[dict, float] | None:
    """Best AX candidate for a description, with ordinals ("second result")."""
    toks = words(target)
    if not toks:
        return None
    candidates = _distinct(candidates)
    ordinal = next((ORDINALS[t] for t in toks if t in ORDINALS), None)
    roles: set[str] | None = None
    for t in toks:
        if t in ROLE_WORDS:
            roles = (roles or set()) | ROLE_WORDS[t]
    content = [t for t in toks if t not in STOP and t not in ORDINALS and t not in ROLE_WORDS]
    # "Open" is a legitimate button label as well as a verb. Prefer an
    # explicit name, including ordinals and numbers that are part of it.
    literal = [t for t in toks if t not in {"the", "a", "an", "please", "this"} and t not in ROLE_WORDS]
    exact = [c for c in candidates if literal and words(element_name(c)) == literal and (not roles or role_of(c) in roles)]
    if exact:
        candidates, content, ordinal = exact, literal, None
    elif not content and literal and ordinal is None:
        content = literal
    scored = [(score_candidate(content, roles, c), c) for c in candidates]
    scored = [(s, c) for s, c in scored if s > 0]
    if not scored:
        return None
    best = max(s for s, _ in scored)
    if best < threshold:
        return None
    if ordinal is None:
        # Equal matches: what sits in an open menu, popover, sheet or dialog
        # wins (it is on top; the one behind may be covered), then the higher.
        def rank(sc):
            score, candidate = sc
            return score, bool(candidate.get("layer")), bool(content and words(element_name(candidate)) == content)

        s, c = max(scored, key=lambda sc: (*rank(sc), -sc[1]["y"]))
        if strict and sum(rank(sc) == rank((s, c)) for sc in scored) > 1:
            return None
        return c, s
    # Ordinals: among good matches, keep the most common role (rows of
    # results rather than the heading that also says "results"), then count
    # in reading order.
    group = [(s, c) for s, c in scored if s >= best - 0.15]
    counts: dict[str, int] = {}
    for _, c in group:
        counts[role_of(c)] = counts.get(role_of(c), 0) + 1
    role = max(counts, key=lambda r: (counts[r], r in INTERACTIVE and r != "AXStaticText"))
    ordered = sorted(
        (c for _, c in group if role_of(c) == role), key=lambda c: (round(c["y"] / 8), c["x"])
    )
    if not ordered:
        return None
    i = len(ordered) - 1 if ordinal == -1 else ordinal - 1
    if i >= len(ordered):
        return None
    return ordered[i], best


class ProviderGrounder:
    """Ask a vision model for one `click X Y` line on the newest frame.

    Works with `gemini-computer-use:<model>` (native computer-use actions on
    a 0-999 grid, mapped back to frame pixels by the adapter), any provider
    that takes images, and local servers (MLX via `mlx_vlm.server` or LM
    Studio) through `openai-compatible:` / `lmstudio:` specs.
    """

    def __init__(self, spec: str, config):
        from ..providers import get_provider

        self.spec = spec
        self.provider = get_provider(spec, config)
        self.name = spec
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    async def locate(self, target: str, frame: Frame) -> tuple[int, int] | None:
        from ..commands import GRID, NORM1000, coordinate_space, grid_to_frame

        if not target.strip() or frame.width <= 0 or frame.height <= 0 or not frame.jpeg:
            return None
        grid = coordinate_space(self.provider) == NORM1000  # e.g. Gemini models point on a 0-1000 grid
        units = (
            f"on a 0-{GRID} grid (0 0 top-left, {GRID} {GRID} bottom-right)"
            if grid
            else f"in screenshot pixels (the screenshot is {frame.width}x{frame.height})"
        )
        prompt = (
            f"Click the center of: {target}.\n"
            f'Reply with exactly one line `click X Y` {units}, or `say "not found"` if it is not visible.'
        )
        msgs = [
            Message("system", "You are a GUI grounding model. Output one command line only."),
            Message("user", prompt),
        ]
        text = ""
        self.calls += 1
        async for chunk in self.provider.stream(msgs, images=[frame], max_tokens=200):
            text += chunk
        t = getattr(self.provider, "timing", None)
        self.input_tokens += getattr(t, "input_tokens", 0) or 0
        self.output_tokens += getattr(t, "output_tokens", 0) or 0
        lines = text.strip().splitlines()
        if len(lines) != 1:
            return None
        width, height = (GRID + 1, GRID + 1) if grid else (frame.width, frame.height)
        p = parse_line(lines[0], width=width, height=height)
        if not isinstance(p, Command) or p.verb != "click" or p.args.get("button") != "left" or p.args.get("count") != 1:
            return None
        if grid:
            p = grid_to_frame(p, frame.width, frame.height)
        if not isinstance(p, Command):
            return None
        return int(p.args["x"]), int(p.args["y"])


AxQuery = Callable[[], Awaitable[list[dict] | None]]
AX_POLL_S = 0.25


class Resolver:
    """Tiers: AX fuzzy match (free, ms) -> a choice question over the numbered
    AX table (Decisions API, text only) -> pixel grounder on the frame."""

    def __init__(
        self,
        ax_query: AxQuery | None,
        grounder: ProviderGrounder | None,
        frame: Callable[[], Frame | None],
        chooser=None,
        max_choices: int = 40,
        *,
        elements: ElementStore | None = None,
        ring: FrameRing | None = None,
    ):
        self.ax_query = ax_query
        self.elements = elements
        self.ring = ring  # a changed frame wakes a pending AX retry
        self.can_share: Callable[[Frame | None], bool] | None = None
        self.grounder = grounder
        self.frame = frame
        self.chooser = chooser  # a Decider; None disables the choice tier
        self.max_choices = max_choices
        self.min_confidence = 0.5
        self.stats = {"ax": 0, "ax_choice": 0, "grounder": 0, "miss": 0}

    def _found(self, c: dict, via: str, t0: float, score: float, target: str) -> Found:
        return Found(
            int(c["x"] + c["w"] / 2),
            int(c["y"] + c["h"] / 2),
            describe(c),
            via,
            (time.perf_counter() - t0) * 1000,
            score,
            role_of(c),
            target,
            _identity(c),
        )

    async def _choose(self, target: str, cands: list[dict]) -> dict | None:
        from ..decide.base import Question

        usable = _distinct(cands, self.frame())
        if not usable:
            return None
        # Reading order, numbered, so "second" and "below X" are answerable.
        usable.sort(key=lambda c: (round(c.get("y", 0) / 8), c.get("x", 0)))
        usable = usable[: self.max_choices]
        options = [f"{i + 1}. {describe(c)}" for i, c in enumerate(usable)]
        options.append("none of these")
        q = Question(
            name="target",
            kind="choice",
            instructions=f"Elements of the app on screen, in reading order (top to bottom). Which one does the user mean by: {target!r}?",
            options=options,
        )
        try:
            async with asyncio.timeout(6):
                answers = await self.chooser.decide([q])
        except Exception:
            return None
        a = answers[0] if isinstance(answers, (list, tuple)) and len(answers) == 1 else None
        if a is None or getattr(a, "choice", None) not in options[:-1]:
            return None
        probs = getattr(a, "probabilities", None) or {}
        if not isinstance(probs, dict):
            return None
        p = probs.get(a.choice, getattr(a, "confidence", None))
        if probs and p is None:
            return None
        if p is not None:
            if not all(type(v) in (float, int) and math.isfinite(v) and 0 <= v <= 1 for v in (p, *probs.values())):
                return None
            if p < self.min_confidence or any(p <= v for k, v in probs.items() if k != a.choice):
                return None
        return usable[options.index(a.choice)]

    async def _matching_table(self, target: str, previous: ElementTable | None) -> None:
        while self.elements is not None:
            previous = await self.elements.next_table(previous)
            if match_ax(target, list(previous.elements.values())):
                return

    async def _wait_for_retry(self, target: str, previous: ElementTable | None, delay: float, seq: int) -> None:
        """Wait up to `delay` for a reason to query AX again: a pushed table
        that matches (never act on its coordinates) or a changed screen frame
        after `seq` (public #71: the control usually appears with the frame,
        so the retry runs then instead of at the end of a fixed delay)."""
        waits: list[Awaitable[Frame | None]] = []
        if self.elements is not None:
            waits.append(self._matching_table(target, previous))
        if self.ring is not None:
            waits.append(self.ring.wait_for(lambda f: f.seq > seq and f.changed, timeout=delay))
        if not waits:
            await asyncio.sleep(delay)
            return
        tasks = [asyncio.ensure_future(w) for w in waits]
        try:
            # The table can be truncated or the client may not push one: the delay still bounds the wait.
            await asyncio.wait(tasks, timeout=delay, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    async def find(self, target: str, *, wait_s: float = 1.5) -> Found | None:
        """AX first (retrying briefly: the element may be about to appear),
        then the grounder."""
        t0 = time.perf_counter()
        if not isinstance(target, str) or not target.strip() or (self.can_share and not self.can_share(self.frame())):
            self.stats["miss"] += 1
            return None
        deadline = t0 + wait_s
        cands: list[dict] | None = None
        while self.ax_query is not None:
            # A table can arrive while the client is answering ax.query.
            previous = self.elements.latest if self.elements is not None else None
            seq = self.ring.seq if self.ring is not None else 0  # a frame during the query wakes the retry
            cands = await self.ax_query()
            if self.can_share and not self.can_share(self.frame()):
                self.stats["miss"] += 1
                return None
            if cands is None:  # client cannot answer AX queries
                break
            cands = _distinct(cands, self.frame()) if isinstance(cands, list) else []
            m = match_ax(target, cands, threshold=self.min_confidence, strict=True)
            if m:
                c, s = m
                self.stats["ax"] += 1
                return self._found(c, "ax", t0, s, target)
            if match_ax(target, cands):
                # The public ranker can pick the visually highest tie for
                # display. A real click must wait for a disambiguating name.
                self.stats["miss"] += 1
                return None
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                break
            await self._wait_for_retry(target, previous, min(AX_POLL_S, remaining), seq)
        if cands and self.chooser is not None:
            choice = await self._choose(target, cands)
            if self.can_share and not self.can_share(self.frame()):
                self.stats["miss"] += 1
                return None
            if choice is not None:
                # The chooser may have taken seconds. Re-read geometry, keeping
                # exactly the same named control and layer.
                if self.ax_query is None:
                    self.stats["miss"] += 1
                    return None
                fresh = await self.ax_query()
                matches = [row for row in _distinct(fresh or [], self.frame()) if _identity(choice) == _identity(row)]
                if len(matches) != 1:
                    self.stats["miss"] += 1
                    return None
                self.stats["ax_choice"] += 1
                return self._found(matches[0], "ax+choice", t0, 0.8, target)
        frame = self.frame()
        if self.grounder is not None and frame is not None and (not self.can_share or self.can_share(frame)):
            try:
                async with asyncio.timeout(15):
                    pt = await self.grounder.locate(target, frame)
            except Exception:
                pt = None
            latest = self.frame()
            if (
                isinstance(pt, (tuple, list)) and len(pt) == 2 and all(type(v) is int for v in pt)
                and 0 <= pt[0] < frame.width and 0 <= pt[1] < frame.height
                and latest is not None and (frame.width, frame.height) == (latest.width, latest.height)
                and (not self.can_share or self.can_share(frame) and self.can_share(latest))
                and (frame.jpeg == latest.jpeg or not latest.changed)
            ):
                self.stats["grounder"] += 1
                return Found(
                    pt[0], pt[1], target, f"grounder:{self.grounder.name}", (time.perf_counter() - t0) * 1000, 0.7,
                    target=target,
                )
        self.stats["miss"] += 1
        return None
