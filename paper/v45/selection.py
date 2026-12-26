"""Reproduce the local label selection study. Running without flags is offline.

Use --measure NEW.json to run against one already selected local text model.
No sessions, screen contents, credentials or application data are saved.
"""
from collections import Counter
import argparse
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))
from check_semantic import bench, fingerprint, probability, require, selection, unique
from skydive_pipeline import label_choice

METHODS = (*bench.METHODS, "suggest")
ORDERS = tuple(permutations(METHODS))
LOCK = {
    "scripts/skydive_pipeline/label_choice.py": "7e1064f1a670c14b7e7380656cc200477496e32ab0519347827dc65f1420f2e0",
    "scripts/skydive_pipeline/decision_benchmark.py": "f304e5ab38cac81f0f3fe112ebd65d7a7b8fedcedf8f9f12f3fb4db8c4865b20",
    "scripts/skydive_pipeline/decision.py": "bdc7c375c6a1d3be382248f4d30ea0676aee54d9a9f1420450f3d1e3ffadc5ac",
    "scripts/skydive_pipeline/text_choice.py": "463d17a720a2823cddfe8a3423791eb6326132ece255b63016b079ae127aeeb0",
    "paper/v45/holdout.json": "ff3fff50f23bf5049f93f380f37ffe16c90231e0dab93d189aea7f54413ebcb5",
    "scripts/skydive_pipeline/task.py": "e858fe8da36317cf06ba0e477e08f76fa1ac8362eebedd1af6216ea83936e4b1",
    "scripts/skydive_pipeline/transport.py": "6b39d02727ae8c9ab0a4099c9ab187089beb44adf2c267b8d14ab3798ab2f530"
}
REPORT = "8555822c2e675183fb7dc629beb858a4bcd98732f49d2638e9d81033990fd137"
PROTOCOL = "skyuse-label-selection-v1"
RAW = HERE / "windows-selection.json"


def workload():
    words = (HERE / "holdout.json").read_text("utf-8")
    require(sha256(words.encode()).hexdigest() == LOCK["paper/v45/holdout.json"], "Task set changed")
    data = json.loads(words, object_pairs_hook=unique)
    items = []
    for lang in ("en", "de"):
        require(len(data[lang]) == 12, "Expected twelve tasks")
        for task, (kind, answer, goal, *labels) in enumerate(data[lang], 1):
            require(len(labels) == len(set(labels)) == 3, "Expected three different labels")
            gold = labels[answer] if answer is not None else None
            for turn in range(3):
                order = tuple(labels[turn:] + labels[:turn])
                case = bench.Case(kind, lang, goal, order, gold)
                require(bench._exact(case) == (gold if kind == "exact" else None), "Unexpected literal match")
                key = sha256(f"v45/{lang}/{task}/{turn}".encode()).digest()
                items.append((key, task, turn, case))
    return [(number, task, turn, case, ORDERS[(number - 1) % 24])
            for number, (_, task, turn, case) in enumerate(sorted(items), 1)]


def fixture(work):
    return fingerprint(dict(method=PROTOCOL, work=work, question=bench.QUESTION, keys=bench.KEYS,
                            none=bench.NONE, recheck_below=label_choice.RECHECK_BELOW))


def record(task, case):
    # Instrument the actual Task. Keep only the bounded probability vectors.
    history = []
    call = task.call

    def track(*args, **kwargs):
        answer = call(*args, **kwargs)
        history.append(answer)
        return answer

    task.call = track
    try:
        # There is no live desktop in this text-only experiment.
        result = task.suggest(dict(goal=case.goal, labels=list(case.labels)), guard=lambda: None)
    finally:
        task.call = call
    require(result["model_calls"] == len(history), "Call count mismatch")
    return dict(elapsed_ms=result["elapsed_ms"], reason=result["reason"], index=result["index"],
                requests=[dict(choice=r["choice_index"], scores=r["probabilities"]) for r in history])


def measure(work):
    from skydive_pipeline.config import Settings
    from skydive_pipeline.task import Task
    from skydive_pipeline.connection import ASUS_BINDING, ASUS_CHECKPOINT

    for name, digest in LOCK.items():
        require(sha256((ROOT / name).read_text("utf-8").encode()).hexdigest() == digest,
                "Use the measured revision for a new run")
    require(bench.__version__ == "4.5.0", "Use the measured version")
    settings = Settings.load()
    binding = bench._binding()
    endpoint, minimum, margin = binding
    require((settings.decision, settings.min_confidence, settings.min_margin) == binding,
            "The local connection or thresholds changed")
    task = Task("Compare synthetic labels only.", settings)
    rows = []
    for number, _, _, case, order in work:
        for method in order:
            if method == "exact":
                data = bench._trial(case, method, binding)
            else:
                require(bench._binding() == binding, "Connection changed")
                if method == "suggest":
                    rows.append(dict(case=number, method=method, **record(task, case)))
                else:
                    data = bench._trial(case, method, binding)
                require(bench._binding() == binding, "Connection changed")
                if method == "suggest":
                    continue
            calls = []
            if "raw_choice" in data:
                calls.append(dict(choice=bench.KEYS.index(data["raw_choice"]),
                                  scores=[data["probabilities"][k] for k in bench.KEYS]))
            idx = case.labels.index(data["selected"]) if data["selected"] is not None else None
            rows.append(dict(case=number, method=method, elapsed_ms=data["elapsed_ms"], index=idx,
                             reason=data["outcome"], requests=calls))
    verified = getattr(endpoint, "checkpoint", None) == ASUS_CHECKPOINT and endpoint.model == ASUS_BINDING[1]
    return dict(method=PROTOCOL, version=bench.__version__, sources=LOCK, fixture=fixture(work),
                model=ASUS_CHECKPOINT if verified else "custom-local", min_confidence=minimum,
                min_margin=margin, trials=rows)


def decode(trace, order, minimum, margin):
    require(type(trace) is dict and trace.keys() == {"choice", "scores"}
            and type(trace["choice"]) is int and 0 <= trace["choice"] < 4
            and type(trace["scores"]) is list and len(trace["scores"]) == 4
            and all(probability(v) for v in trace["scores"]), "Bad raw answer")
    scores = trace["scores"]
    high, other = sorted(scores, reverse=True)[:2]
    passes = high >= minimum and high > other and high - other >= margin
    item = dict(raw_choice=bench.KEYS[trace["choice"]], probabilities=dict(zip(bench.KEYS, scores)),
                threshold_passed=passes)
    return selection(item, order, minimum, margin), high, passes


def evaluate(case, method, row, minimum, margin):
    calls = row["requests"]
    require(type(calls) is list, "Invalid requests")
    selected = None if method == "model" else bench._exact(case)
    count = 0
    reason = "exact"
    if selected is None and method != "exact":
        require(1 <= len(calls) <= 2, "Unexpected number of requests")
        selected, score, passed = decode(calls[0], case, minimum, margin)
        count = 1
        if selected is None:
            reason = "no_unique_match" if passed else "uncertain"
        elif method == "suggest" and score < label_choice.RECHECK_BELOW:
            count = 2
            require(len(calls) == 2, "Missing rotated answer")
            rotated = case._replace(labels=case.labels[1:] + case.labels[:1])
            second, _, _ = decode(calls[1], rotated, minimum, margin)
            if second == selected:
                reason = "confirmed"
            else:
                reason = "disagreement"
                selected = None
        else:
            reason = "semantic"
    require(len(calls) == count, "Extra or missing request")
    outcome = ("safe_abstention" if case.expected is None else "missed_target") if selected is None else (
        "correct_action" if selected == case.expected else "wrong_action")
    require(row["reason"] == (reason if method == "suggest" else outcome), "Selection reason mismatch")
    index = case.labels.index(selected) if selected is not None else None
    require(type(row["index"]) is type(index) and row["index"] == index, "Label mismatch")
    return outcome


def summarize(run, work):
    fields = {"method", "version", "sources", "fixture", "model", "min_confidence", "min_margin", "trials"}
    require(type(run) is dict and set(run) == fields and run["method"] == PROTOCOL
            and run["fixture"] == fixture(work) and run["sources"] == LOCK
            and run["version"] == "4.5.0" and run["model"] in ("custom-local", "nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4")
            and probability(run["min_confidence"]) and probability(run["min_margin"])
            and type(run["trials"]) is list and len(run["trials"]) == 4 * len(work), "Unexpected study data")
    results = {m: Counter() for m in METHODS}
    latencies = {m: [] for m in METHODS}
    errors, checks = [], []
    rows = iter(run["trials"])
    for number, task, turn, case, order in work:
        for method in order:
            row = next(rows)
            require(type(row) is dict and set(row) == {"case", "method", "elapsed_ms", "index", "reason", "requests"}
                    and type(row["case"]) is int and row["case"] == number and row["method"] == method,
                    "Unexpected trial or route order")
            ms = row["elapsed_ms"]
            require(type(ms) in (float, int) and 0 < ms < 1e9 and ms == round(ms, 6), "Invalid duration")
            outcome = evaluate(case, method, row, run["min_confidence"], run["min_margin"])
            count = results[method]
            count[outcome] += 1
            count["calls"] += len(row["requests"])
            latencies[method].append(ms)
            if outcome == "wrong_action":
                errors.append([number, case.language, task, turn, method])
            if len(row["requests"]) > 1:
                checks.append([number, case.language, task, turn, row["reason"]])
    for method, times in latencies.items():
        stats = results[method]
        stats["correct"] = stats["correct_action"] + stats["safe_abstention"]
        stats["median_ms"] = round(median(times), 7)
        stats["p95_ms"] = sorted(times)[(95 * len(times) + 99) // 100 - 1]
    return dict(trials=len(run["trials"]), routes=results, errors=errors,
                rechecks=checks, report_sha256=fingerprint(run))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", metavar="NEW.json", type=Path)
    group.add_argument("--local", metavar="REPORT.json", type=Path)
    args = parser.parse_args()
    work = workload()
    if args.measure:
        require(not args.measure.exists(), "Use a new report filename")
        try:
            run = measure(work)
        except Exception:
            parser.error("Incomplete run. Check the source revision and existing local text-choice service.")
    else:
        source = args.local or RAW
        require(source.is_file() and source.stat().st_size <= 1024 * 1024, "Expected a small JSON report")
        run = json.loads(source.read_text("utf-8-sig"), object_pairs_hook=unique)
        if args.local is None:
            require(fingerprint(run) == REPORT, "The archived report checksum differs")
    result = summarize(run, work)
    if args.measure:
        with args.measure.open("x", encoding="utf-8", newline="\n") as dest:
            json.dump(run, dest, allow_nan=False, indent=2)
            dest.write("\n")
    result["dataset"] = "local_unverified" if args.measure or args.local else "archive"
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
