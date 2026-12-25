"""MCP adapter. No raw goal, permission, window ID, label or preview is persisted."""
from __future__ import annotations

from collections import OrderedDict
import re
import threading

from . import memory_store as store

_SCOPE = (
    ("tutorial", r"tutorial|übun\w*|training"),
    ("learning", r"lernen|scan|lernmodus|inventory|index\w*"),
    ("live", r"live|begleitung|guide"),
    ("voice", r"voice|audio|dictate|mikrofon|sprache|speech"),
    ("models", r"modell\w*|models?|inference"),
    ("browser", r"browser|chrome|safari|firefox|edge|website|webseite|web"),
    ("editor", r"editor|notepad|textedit|schreiben|write|type|tippen"),
    ("studio", r"studio|skyuse"),
)
_active = OrderedDict()
_lock = threading.Lock()


def _topic(goal):
    words = str(goal)[:600].casefold()
    return next((tag for tag, terms in _SCOPE if re.search(r"\b(?:" + terms + r")\b", words)), "desktop")


def query(args):
    try:
        if not args:
            return store.status()
        if not args.get("query", "").strip() and not args.get("topic"):
            raise ValueError("Provide a search term or a memory topic.")
        return store.find(args.get("query", ""), topic=args.get("topic"), limit=args.get("limit", 5),
                          semantic=args.get("semantic", False))
    except (OSError, KeyError, store.sqlite3.Error):
        raise ValueError(store.INVALID) from None


def after(name, args, result):
    if not isinstance(result, dict):
        return result
    token = result.get("session") if name == "skyuse_start" else args.get("session")
    if not isinstance(token, str):
        return result
    if name == "skyuse_stop" or result.get("stopped"):
        with _lock:
            _active.pop(token, None)
        return result
    if result.get("error"):
        return result
    try:
        if name == "skyuse_start":
            if not store.status()["enabled"]:
                return result
            topic = _topic(args.get("goal", ""))
            with _lock:
                _active[token] = topic
                if len(_active) > 64:
                    _active.popitem(last=False)
            prior = store.verification_history(topic)
            if prior:
                result = dict(result, memory=prior)
        elif name == "skyuse_observe" and args.get("verify_goal") is True:
            outcome = result.get("verification") or {}
            if (isinstance(outcome, dict) and outcome.get("matched") is True and outcome.get("matches") == 1
                    and not result.get("timed_out") and result.get("stream", {}).get("foreground") is not False):
                with _lock:
                    topic = _active.pop(token, None)
                if topic:
                    store.verified(topic, outcome.get("source"))
    except store._ERRORS:
        # A failed optional store must never invalidate a successful action or cause a retry.
        pass
    return result
