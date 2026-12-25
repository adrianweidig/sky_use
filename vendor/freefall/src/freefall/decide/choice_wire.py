"""Shared categorical System One translation for SkyUse and keyless loopback classifiers.

No client configuration, model discovery or HTTP imports. Keys identify positions
rather than model-visible UI strings, which remain untrusted descriptions.
"""

from __future__ import annotations

import math

from .base import Answer
from .structured import levels


def options(q):
    if q.kind == "predicate":
        return ["No", "Yes"]
    if q.kind == "score":
        return levels(q)
    return list(q.options)


def question(q, name, *, criteria=False):
    labels = {f"C{i}": label for i, label in enumerate(options(q))}
    if criteria:
        return {"type": "choice", "instructions": q.instructions, "criteria": labels}
    return {
        "name": name,
        "type": "choice",
        "instructions": q.instructions,
        "choices": [{"value": key, "description": label} for key, label in labels.items()],
    }


def row(raw, name, size):
    """Check all labels and confidence, then reorder the scores by option index."""
    keys = [f"C{i}" for i in range(size)]
    if not isinstance(raw, dict) or raw.get("type", "choice") != "choice" or raw.get("name", name) != name:
        raise ValueError()
    probs = raw["probabilities"]
    values = probs if isinstance(probs, dict) else {p["value"]: p["probability"] for p in probs}
    if len(probs) != size or set(values) != set(keys):
        raise ValueError()
    winner = keys.index(raw["choice"])
    confidence = raw["confidence"]
    if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
        raise ValueError()
    if not math.isclose(confidence, values[raw["choice"]], abs_tol=0.001):
        raise ValueError()
    return winner, [values[k] for k in keys]


def answer(q, winner, weights, *, backend, minimum=0.65, margin=0.15):
    labels = options(q)
    if (
        type(winner) is not int or not 0 <= winner < len(labels)
        or not isinstance(weights, list) or len(weights) != len(labels)
        or any(type(p) not in (float, int) or not 0 <= p <= 1 for p in weights)
        or not math.isclose(sum(weights), 1.0, abs_tol=0.001)
        or weights[winner] != max(weights)
    ):
        raise ValueError()
    total = sum(weights)
    weights = [p / total for p in weights]
    if q.name in ("target", "risk"):
        first, second = sorted(weights, reverse=True)[:2]
        if first < minimum or first <= second or first - second < margin:
            raise ValueError()
    item = Answer(q.name, q.kind, backend=backend)
    if q.kind == "predicate":
        item.probability = weights[1]
    elif q.kind == "score":
        item.score = sum(i * p for i, p in enumerate(weights))
    else:
        item.choice = labels[winner]
        item.probabilities = dict(zip(labels, weights, strict=True))
        item.confidence = weights[winner]
    return item
