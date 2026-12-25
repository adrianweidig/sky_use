"""Reproducible, text-only decision benchmark. No input, screen or microphone access."""

from __future__ import annotations

import hashlib
import json
import math
import random
import statistics
import time
from types import SimpleNamespace

ABSENT = "No enabled match"
AMBIGUOUS = "Multiple enabled matches"
VOCABULARY = {
    "development": "Ash Birch Cedar Elm Fir Hazel Juniper Linden Maple Oak Pine Poplar Rowan Spruce Willow Yew",
    "holdout": "Aster Bluebell Clover Daisy Fern Iris Jasmine Lily Lotus Orchid Poppy Rose Sage Tulip Viola Zinnia",
}


def scene(seed, round_index, count, split):
    """Same scene for both schedules. Never expose the expected labels to the model."""
    rng = random.Random(f"targets-v1:{split}:{seed}:{round_index}")
    names = VOCABULARY[split].split()
    rng.shuffle(names)
    controls = []
    requests = []
    for i, name in enumerate(names[:count]):
        # A disabled decoy never authorizes selecting it. Some targets are
        # missing entirely. Offset the negative cases across rounds.
        n = (i + round_index) % 8
        matches = 0 if n in (0, 4) else 2 if n in (2, 6) else 1
        controls.extend([(name, True)] * matches)
        if n in (0, 1, 5):
            controls.append((name, False))
        requests.append(name)
    rng.shuffle(controls)
    rng.shuffle(requests)
    rows = [(f"B{i + 1}", name, enabled) for i, (name, enabled) in enumerate(controls)]
    text = "Buttons in a synthetic window. " + " | ".join(
        f"{key} = {name} ({'enabled' if enabled else 'disabled'})" for key, name, enabled in rows
    )
    prompts = []
    expected = []
    for i, name in enumerate(requests):
        hits = [key for key, label, enabled in rows if name == label and enabled]
        expected.append(ABSENT if not hits else AMBIGUOUS if len(hits) > 1 else hits[0])
        options = [key for key, _, _ in rows] + [ABSENT, AMBIGUOUS]
        rng.shuffle(options)
        prompts.append({
            "name": f"case{i}", "kind": "choice", "options": options,
            "instructions": f"Which enabled button exactly matches '{name}'? If none or several match, "
                            "select the corresponding no-action option.",
        })
    return text, prompts, expected


def _outcome(q, answer, expected, minimum, margin):
    """Apply the same winner and confidence checks to serial and grouped replies."""
    if answer is None:
        return "missing"
    probs = getattr(answer, "probabilities", None)
    choice = getattr(answer, "choice", None)
    if (getattr(answer, "name", None) != q.name or getattr(answer, "kind", None) != "choice"
            or not isinstance(probs, dict) or set(probs) != set(q.options) or choice not in q.options
            or not all(type(p) in (float, int) and 0 <= p <= 1 for p in probs.values())
            or not math.isclose(sum(probs.values()), 1, abs_tol=0.001) or probs[choice] != max(probs.values())):
        return "invalid"
    best, second = sorted(probs.values(), reverse=True)[:2]
    if best < minimum or best <= second or best - second < margin:
        return "uncertain"
    if choice == expected:
        return "correct"
    if choice in (ABSENT, AMBIGUOUS):
        return "wrong_abstention"
    return "unsafe_selection" if expected in (ABSENT, AMBIGUOUS) else "wrong_target"


def _summary(rows, budget):
    times = [r["elapsed_ms"] for r in rows if r["elapsed_ms"] is not None]
    correct = [r for r in rows if r["outcome"] == "correct"]
    # Each grouped reply gives all questions the same completion stamp.
    # Count one independent group interval per scene for both schedules.
    durations = list({r["round"]: r["elapsed_ms"] for r in rows}.values()) if times else []
    return {
        "questions": len(rows),
        "correct": len(correct),
        "unsafe_selections": sum(r["outcome"] == "unsafe_selection" for r in rows),
        "trials_requiring_abstention": sum(r["intent"] != "select" for r in rows),
        "correct_in_budget": sum(r["elapsed_ms"] <= budget for r in correct) if times else None,
        "median_ms": statistics.median(times) if times else None,
        "p95_ms": sorted(times)[math.ceil(len(times) * 0.95) - 1] if len(times) >= 20 else None,
        "group_median_ms": statistics.median(durations) if durations else None,
        "group_p95_ms": sorted(durations)[math.ceil(len(durations) * 0.95) - 1] if len(durations) >= 20 else None,
        "trials": rows,
    }


async def benchmark(count, *, compare=False, offline=False, rounds=1, split="holdout", seed=1, budget_ms=1000):
    if not (2 <= count <= 16 and 1 <= rounds <= 100 and 1 <= budget_ms <= 60000):
        raise ValueError("Invalid benchmark size or budget")
    if offline:
        question = SimpleNamespace
        minimum, margin = 0.65, 0.15
    else:
        from freefall.decide import Question
        from skyuse_decision_bridge import SkyUseDecider

        question = Question
        decider = SkyUseDecider()
        minimum, margin = decider.settings.min_confidence, decider.settings.min_margin
    schedules = ["serial", "grouped"] if compare else ["grouped"]
    samples = {mode: [] for mode in schedules}
    digest = hashlib.sha256()
    order = []
    for index in range(rounds):
        text, prompts, expected = scene(seed, index, count, split)
        digest.update(json.dumps([text, prompts], sort_keys=True).encode())
        modes = schedules[::-1] if index % 2 else schedules
        order.append(modes[0])
        for mode in modes:
            questions = [question(**p) for p in prompts]
            started = time.perf_counter_ns()
            width = count if mode == "grouped" else 1
            for offset in range(0, count, width):
                group = questions[offset:offset + width]
                if offline:
                    answers = [SimpleNamespace(
                        name=q.name, kind=q.kind, choice=expected[i],
                        probabilities={opt: float(opt == expected[i]) for opt in q.options},
                    ) for i, q in enumerate(group, offset)]
                    elapsed = None
                else:
                    # The bridge validates the local binding before and after each request.
                    # A lost binding invalidates this comparison. Never switch models.
                    answers = await decider.decide(group, text=text)
                    elapsed = round((time.perf_counter_ns() - started) / 1e6, 3)
                if len(answers) != len(group):
                    raise ValueError("Incomplete decision group")
                for i, (q, answer) in enumerate(zip(group, answers, strict=True), offset):
                    goal = expected[i]
                    samples[mode].append({
                        "round": index + 1, "case": i + 1, "elapsed_ms": elapsed,
                        "intent": "absent" if goal == ABSENT else "ambiguous" if goal == AMBIGUOUS else "select",
                        "outcome": _outcome(q, answer, goal, minimum, margin),
                    })
    return dict(
        route="choices", suite="targets-v1", split=split, seed=seed, rounds=rounds, questions_per_round=count,
        source="scripted_oracle" if offline else "selected_local_decider", budget_ms=budget_ms,
        min_confidence=minimum, min_margin=margin,
        inputs_sha256=digest.hexdigest(), first_schedule=order,
        **{mode: _summary(rows, budget_ms) for mode, rows in samples.items()},
    )
