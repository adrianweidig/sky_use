"""Local setup checks with aggregate results and no desktop access."""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from statistics import median
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))


def index(samples=200):
    from skydive_pipeline import learning
    start = time.perf_counter_ns()
    data = learning._index()[0]
    load = (time.perf_counter_ns()-start)/1e6
    items = list(data["items"].values())
    if not items:
        return {"error": "empty_index", "next": "Run skyuse learn scan to opt in."}
    durations = []
    hits = unique = 0
    for i in range(samples):
        # Cycle through registered names, discarding the result after counting.
        name = items[(i*len(items)//samples) % len(items)]["name"][:96]
        if not learning._normal(name):
            continue
        start = time.perf_counter_ns()
        answer = learning.find(name, limit=3)
        durations.append((time.perf_counter_ns()-start)/1e6)
        hits += int(any(r["name"] == name for r in answer["matches"]))
        unique += int(answer["unique"])
    if not durations:
        return {"error": "no_searchable_names"}
    return dict(route="index", apps=len(items), samples=len(durations), matched_top_three=hits,
                unique=unique, initial_read_ms=round(load,3), median_ms=round(median(durations),3),
                p95_ms=round(sorted(durations)[(95*len(durations)-1)//100],3))


async def choices(count, compare=False):
    from freefall.decide import Question
    from skyuse_decision_bridge import SkyUseDecider
    labels = "Amber Jade Coral Violet Ruby Azure Teal Silver Turquoise Indigo Cyan Gold Ivory Brown Olive Scarlet".split()
    if type(count) is not int or not 2 <= count <= len(labels):
        raise ValueError("invalid number of choices")
    decider = SkyUseDecider()
    options = labels[:count]
    items = [Question(f"item{i}", "choice", f"Which of the listed labels exactly matches target {i}? "
                      "Choose the matching label.", options) for i in range(count)]
    evidence = "Synthetic label table. " + ", ".join(f"target {i} is {name}" for i, name in enumerate(options))
    out = dict(route="choices", questions=count, parallel_limit=decider.settings.live.parallel,
               dispatch="parallel" if getattr(decider.endpoint,"protocol","systemone")=="decide" else "native_batch")
    for mode in (["serial","grouped"] if compare else ["grouped"]):
        start = time.perf_counter_ns()
        if mode == "serial":
            answers = []
            for item in items:
                answers.extend(await decider.decide([item],text=evidence))
        else:
            answers = await decider.decide(items,text=evidence)
        elapsed = (time.perf_counter_ns()-start)/1e6
        correct = sum(answer.choice == label for answer,label in zip(answers,options,strict=True))
        out[mode] = dict(correct=correct,elapsed_ms=round(elapsed,1))
    return out


def main(args=None):
    parser = argparse.ArgumentParser(prog="skyuse measure", description=__doc__)
    sub = parser.add_subparsers(dest="check", required=True)
    sub.add_parser("index", help="Time local lookups. Output contains no application names or paths.")
    local = sub.add_parser("choices", help="Send synthetic questions to the selected local decider. No model is started.")
    local.add_argument("--questions",type=int,choices=range(2,17),default=8)
    local.add_argument("--compare",action="store_true",help="Compare serial and grouped decisions. Doubles the workload.")
    local.add_argument("--suite", choices=("labels", "targets"), default="labels", help="Target selection includes abstention.")
    local.add_argument("--offline", action="store_true", help="Targets only. Scripted answers without timing or services.")
    local.add_argument("--rounds", type=int, default=1, help="Targets only. 1 to 100 scenes.")
    local.add_argument("--split", choices=("development", "holdout"), default="holdout")
    local.add_argument("--seed", type=int, default=1)
    local.add_argument("--budget-ms", type=int, default=1000, help="Targets only. Completion budget from the start of each group.")
    options = parser.parse_args(args)
    try:
        if options.check == "index":
            result = index()
        elif options.suite == "targets":
            from skydive_pipeline.choice_benchmark import benchmark

            if not (1 <= options.rounds <= 100 and 1 <= options.budget_ms <= 60000):
                parser.error("--rounds must be 1..100 and --budget-ms 1..60000")
            result = asyncio.run(benchmark(
                options.questions, compare=options.compare, offline=options.offline,
                rounds=options.rounds, seed=options.seed, split=options.split, budget_ms=options.budget_ms,
            ))
        elif options.offline or (options.rounds, options.split, options.seed, options.budget_ms) != (1, "holdout", 1, 1000):
            parser.error("--offline and custom benchmark settings require --suite targets")
        else:
            result = asyncio.run(choices(options.questions,options.compare))
    except Exception as exc:
        # Keep prompts, credentials, endpoint details, paths and labels out of diagnostics.
        result = dict(error="measurement_unavailable",error_type=type(exc).__name__)
        if options.check == "choices":
            result["next"] = "Check skyuse companion status and your local decision connection."
    print(json.dumps(result,ensure_ascii=False))
    return int("error" in result)


if __name__=="__main__":
    raise SystemExit(main())
