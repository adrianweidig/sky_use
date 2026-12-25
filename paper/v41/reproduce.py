"""Reproduce the 4.1 systems note without a desktop, model, network or third-party packages."""

from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from decision_concurrency import SEED, WIDTHS, schedules, statistics  # noqa: E402

REPS = 20_000
FILES = (
    "benchmarks/fixtures/text-actions.json", "paper/v41/decision-trial.json",
    "paper/v41/live-trial.json", "paper/data/desktop.json",
)


def read(path):
    return json.loads((ROOT / path).read_bytes())


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(design, doc):
    require(len(design) == 10 and all(set(row) == set(WIDTHS) for row in design), "Design")
    for position in zip(*design):
        require(Counter(position) == Counter({w: 2 for w in WIDTHS}), "Positions")
    adjacent = Counter((a, b) for r in design for a, b in zip(r, r[1:]))
    require(adjacent == Counter({(a, b): 2 for a in WIDTHS for b in WIDTHS if a != b}), "Transitions")
    require(doc["fixture"] == FILES[0], "Fixture")
    rng = random.Random(SEED)
    for block, row in enumerate(design):
        order = list(range(16))
        rng.shuffle(order)
        for pos, width in enumerate(row):
            record = doc["rows"][5 * block + pos]
            require(record["width"] == width and record["block"] == block, "Order")
            require(order == [c[0] for c in record["calls"]], "Paired items")
            require(all(c[2] == "ok" for c in record["calls"]), "Published run has 800 correct answers")


def compare(doc):
    """Resample whole rows of the crossover. Retain all within-row pairings."""
    rows = doc["rows"]
    sums = {w: [r["elapsed_us"] for r in rows if r["width"] == w] for w in WIDTHS}
    ids = list(range(len(schedules())))
    speeds = {w: [16e6 / n for n in values] for w, values in sums.items()}
    ratios = {}
    rng = random.Random(SEED)
    draws = [rng.choices(ids, k=len(ids)) for _ in range(REPS)]
    for base, alt in [(1, 2), (1, 4), (1, 8), (1, 16), (8, 16)]:
        def ratio(sample):
            return sum(sums[base][i] for i in sample) / sum(sums[alt][i] for i in sample)
        resampled = sorted(ratio(xs) for xs in draws)
        omitted = [ratio(ids[:i] + ids[i + 1:]) for i in ids]
        ratios[f"{alt}/{base}"] = dict(
            ratio=round(ratio(ids), 4),
            interval=[round(resampled[rank - 1], 4) for rank in [REPS // 40, 39 * REPS // 40]],
            omit_one=[round(min(omitted), 4), round(max(omitted), 4)],
            wins=sum(y > x for x, y in zip(speeds[base], speeds[alt])),
        )
    return ratios, {str(w): [round(x, 3) for x in s] for w, s in speeds.items()}


def reaction(doc):
    """Measure separate UI boundaries. The selected recording has no model inference."""
    events = doc["events"]
    fixture = doc["fixture"]
    end = next(row["data"] for row in events if row["event"] == "ended")
    require(end["reason"] == "manual_stop" and end["effect_unknown"] is False, "Stop")
    require((end["requests"], end["applied"], end["actions"]) == (4, 2, 2), "Live actions")
    require(not end["mic"] and not end["verified"], "Live channel")
    require([e["n"] for e in fixture if e["event"] == "typed"] == list(range(1, 11)), "Title length")
    require([e["n"] for e in fixture if e["event"] == "saved"] == [10], "Exactly one save")
    def at(name, seq=events):
        return max(e["t"] for e in seq if e["event"] == name)
    def elapsed(start, finish):
        require(finish >= start, "Event order")
        return round(1000 * (finish - start))
    return dict(
        initial_ms=next(row["data"]["elapsed_ms"] for row in events if row["event"] == "found"),
        typed_ms=elapsed(at("request 2"), at("typed", fixture)),
        saved_ms=elapsed(at("request 3"), at("saved", fixture)),
        readback_ms=elapsed(at("request 4"), at("found")),
        hide_ms=elapsed(at("esc"), at("overlay hidden")),
        idle_ms=elapsed(at("esc"), at("studio idle")), frames=end["frames"], session_ms=end["elapsed_ms"],
    )


def previous(doc):
    """Previous 3.2 host experiment, preserved at its original version."""
    out = {}
    for key in ("cu", "sk"):
        rows = doc[key]["rows"]
        require(len(rows) == 16 and len({(r["block"], r["position"]) for r in rows}) == 16, "Desktop sample")
        require(all(r["readback" if key == "cu" else "accepted"] for r in rows), "Receipt")
        combined = [r["action_ms"] + r["state_ms"] for r in rows]
        out[key] = dict(
            version=doc[key]["version"], pairs=len(rows),
            dispatch=round(median(r["action_ms"] for r in rows), 2),
            read=round(median(r["state_ms"] for r in rows), 2),
            combined=round(median(combined), 2), total=round(sum(combined), 2),
        )
    require([r["event"] for r in doc["cu"]["rows"]] == [r["event"] for r in doc["sk"]["rows"]], "Paired sequence")
    return out


def results():
    doc = read(FILES[1])
    verify(schedules(), doc)
    summary = statistics(doc)
    ratios, speeds = compare(doc)
    return dict(
        schema=1, resamples=REPS, seed=SEED, trials=summary, throughput_ratio=ratios,
        block_rates=speeds, live=reaction(read(FILES[2])), historical=previous(read(FILES[3])),
        # Normalize text checkouts on Windows in addition to the repository attributes.
        sha256={path: hashlib.sha256((ROOT / path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
                for path in FILES},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare the complete derived dataset with the publication")
    args = parser.parse_args()
    measured = results()
    if args.check:
        require(measured == read("paper/v41/summary.json"), "Published figures or source files changed")
        print("Checked 800 choices, 10 paired blocks, 32 historical action/read pairs and a four-request Live trace.")
    else:
        print(json.dumps(measured, indent=2))
