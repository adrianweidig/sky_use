"""Opt-in local advice on caller-supplied labels. Never reads a window or issues input."""
from time import perf_counter_ns
from unicodedata import category
from urllib.parse import urlsplit

from .anchors import normalized


NONE = "No unique match"
QUESTION = ("Which single label matches the goal in wording or meaning? Ignore case and extra "
            "spaces. Choose 'No unique match' if none or several fit. Do not guess missing details.")
RECHECK_BELOW = 0.90
MAX_LABELS = 8


def _check_text(value, limit):
    if (type(value) is not str or len(value) > limit or not value.strip()
            or any(category(c) in {"Cc", "Cs", "Zl", "Zp"} for c in value)):
        raise ValueError(f"Nur einzeiligen Text mit 1 bis {limit} Zeichen angeben.")


def validate_request(opts):
    """Also called by session workers receiving transport requests directly."""
    if set(opts) - {"op", "session", "suggest", "timeout_ms", "after_frame"}:
        raise ValueError("suggest nur mit session und optional after_frame oder timeout_ms nutzen.")
    request = opts.get("suggest")
    if type(request) is not dict or set(request) != {"goal", "labels"}:
        raise ValueError("Für suggest genau goal und labels angeben.")
    _check_text(request["goal"], 250)
    labels = request["labels"]
    if type(labels) is not list or not 2 <= len(labels) <= MAX_LABELS:
        raise ValueError(f"2 bis {MAX_LABELS} Beschriftungen angeben.")
    for label in labels:
        _check_text(label, 180)
        if normalized(label) == normalized(NONE):
            raise ValueError("Die Option für fehlende Treffer ist reserviert.")


def suggest(task, request, *, guard):
    """Return a zero-based index or abstain. A suggestion is never a verified UI target."""
    validate_request({"suggest": request})
    start = perf_counter_ns()
    goal, labels = request["goal"], tuple(request["labels"])
    calls = 0

    def result(index, reason):
        return dict(advisory=True, verified=False, source="provided_text",
                    index=index, reason=reason, model_calls=calls,
                    elapsed_ms=(perf_counter_ns() - start) / 1_000_000)

    wanted = normalized(goal)
    names = [normalized(v) for v in labels]
    if names.count(wanted) == 1:
        return result(names.index(wanted), "exact")
    if len(set(names)) != len(names):
        return result(None, "duplicate_labels")

    from .connection import capabilities, local_decider, require_input
    from .decision import trusted_choice
    from .text_choice import choose

    settings = task.settings
    endpoint = require_input(settings, "text")
    if (not local_decider(endpoint) or "choice" not in capabilities(endpoint)
            or urlsplit(endpoint.url).hostname not in ("127.0.0.1", "::1")):
        raise ValueError("Für Vorschläge ist eine lokale Textauswahl über 127.0.0.1 oder ::1 erforderlich.")
    keys = (*"ABCDEFGH"[:len(labels)], "NONE")

    def query(order):
        nonlocal calls
        guard()
        answer = task.call(choose, endpoint, goal, QUESTION, [*order, NONE], keys=keys, guard=guard)
        calls += 1
        raw = keys[answer["choice_index"]]
        scores = dict(zip(keys, answer["probabilities"], strict=True))
        pick, _ = trusted_choice(dict(choice=raw, probabilities=scores), keys,
                                 settings.min_confidence, settings.min_margin)
        if not pick or pick == "NONE":
            return None, "uncertain" if not pick else "no_unique_match"
        return labels.index(order[keys.index(pick)]), scores[pick]

    first, score = query(labels)
    if first is None:
        return result(None, score)
    if score >= RECHECK_BELOW:
        return result(first, "semantic")
    # Change every button's position. Keep the final abstention option fixed.
    other, _ = query(labels[1:] + labels[:1])
    if other != first:
        return result(None, "disagreement")
    return result(first, "confirmed")
