"""A single short-lived direction, never a saved desktop command or preview."""
from dataclasses import dataclass
import re
from time import monotonic

from .live_scope import split_grant
from .local_commands import scroll_ticks


_MORE = re.compile(r"(?:noch +ein +stück|weiter *scrollen|a +little +more)\b", re.I)
_UNCLEAR = re.compile(r"(?:weiter|nochmal|noch +einmal|noch +mehr|more|again)[.!?]?", re.I)


def request(text):
    """True for an exact request, False for a rejected continuation, None otherwise."""
    grant, task = split_grant(text)
    task = task.strip()
    match = _MORE.match(task)
    if match:
        return not grant and task[match.end():] in ("", ".", "!")
    if _UNCLEAR.fullmatch(task):
        return False
    return None


def active(state):
    return (state.get("foreground") is True and not state.get("read_only") and not state.get("is_screen")
            and state.get("input") is not False and not state.get("stopped") and not state.get("error")
            and not state.get("requires_user_resume"))


def _scope(live):
    opts = live.opts
    if (live.screen or live.full_access or live.controller or opts.full_access or opts.screen
            or not opts.share_window or opts.apply is not True or live.uncertain or live.verified
            or opts.provider or live.config is not None or opts.decider != "local" or opts.ground or opts.watch
            or live.inbox.conflicts != live.inbox.at_claim
            or live.inbox.reason or live.status == "paused" or not live.token or not live.lease):
        return None
    return (live.token, live.generation, opts.window, tuple(live.target["bounds"]), tuple(opts.region),
            opts.whole_window, opts.activate, opts.mic, opts.stdio, live.inbox.conflicts)


@dataclass(frozen=True)
class Scroll:
    scope: tuple
    lease: object
    ticks: int
    deadline: float

    @classmethod
    def candidate(cls, live, text):
        ticks = scroll_ticks(text)
        if ticks is not None and (scope := _scope(live)) is not None:
            return cls(scope, live.lease, ticks, monotonic() + 10)

    def current(self, live):
        return (monotonic() < self.deadline and self.lease is live.lease
                and self.scope == _scope(live))

    def confirmed(self, live, portal, result):
        posted = getattr(portal, "posted_scroll", None)
        return (posted is not None and posted[2] == self.ticks and live.in_region(posted[:2])
                and result.get("route") == "local" and result["outcome"] == "completed"
                and result["applied"] == result["actions"] == 1 and not result["effect_unknown"]
                and self.current(live))

    def command(self):
        return "scroll up a little" if self.ticks > 0 else "scroll down a little"

    def permits(self, live, state, plan):
        return (active(state) and self.current(live) and len(plan) == 1 and plan[0]["action"] == "wheel"
                and plan[0].get("via") == "preview"
                and plan[0].get("ticks") == (1 if self.ticks > 0 else -1))
