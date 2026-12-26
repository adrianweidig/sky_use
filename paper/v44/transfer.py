"""Seven-language button order study. Default execution verifies the public data offline.

Use --measure NEW.json to run the cases with an already connected local model.
Run this standalone program from the repository. No desktop session is needed.
"""
import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "benchmarks"))
import check_semantic as scorer
from check_semantic import bench, fingerprint, require, unique

LANGUAGES = ("en", "de", "es", "it", "fr", "pt", "zh")
KEY = (("exact", 0), ("exact", 2), ("semantic", 1), ("semantic", 2),
       ("semantic", 0), ("absent", None), ("absent", None), ("ambiguous", None))
FIXTURE_SHA256 = "6d80f62c96a4dda8c21f4eef135844ff3c8e435f63bbe1d9dbc438afdee1eb80"
REPORT_SHA256 = "081cb0b6229efaa82407caa2d5d5d9f7437f912a2256c9fbde16f521e75a28b7"
REFERENCE = HERE / "windows-transfer.json"


def schedule():
    """Deterministic interleaving. Every route order sees 7 exact and 21 other cases."""
    labels = json.loads((HERE / "labels.json").read_text("utf-8"), object_pairs_hook=unique)
    require(set(labels) == set(LANGUAGES), "Expected all seven languages")
    pools = {True: [], False: []}
    for lang in LANGUAGES:
        require(len(labels[lang]) == len(KEY), "Expected eight tasks per language")
        for task, ((kind, gold), fields) in enumerate(zip(KEY, labels[lang]), 1):
            goal, *buttons = fields
            require(len(buttons) == 3 and len(set(buttons)) == 3
                    and all(type(v) is str and v.strip() for v in fields), "Invalid labels")
            answer = None if gold is None else buttons[gold]
            for rotation in range(3):
                options = tuple(buttons[rotation:] + buttons[:rotation])
                case = bench.Case(kind, lang, goal, options, answer)
                require(bench._exact(case) == (answer if kind == "exact" else None),
                        "Exact outcome differs from the predeclared key")
                rank = sha256(f"v44/{task}/{lang}/{rotation}".encode("ascii")).digest()
                pools[kind == "exact"].append((rank, task, rotation, case))

    for pool in pools.values():
        pool.sort(reverse=True)
    for position in range(168):
        block, order = divmod(position, len(bench.ORDERS))
        _, task, rotation, case = pools[(block + order) % 4 == 0].pop()
        yield task, rotation, case


def fixture_for(items):
    return dict(cases=[dict(case=i, **c._asdict()) for i, (_, _, c) in enumerate(items, 1)],
                question=bench.QUESTION, keys=bench.KEYS, last_option=bench.NONE, orders=bench.ORDERS)


@contextmanager
def study(items):
    # The 4.4 CLI and offline verifier read module-level input tables. Replace
    # only those inputs in this single-process script. No model or timing stubs.
    require(items == tuple(schedule()), "Task or rotation IDs changed")
    fixture = fixture_for(items)
    require(fingerprint(fixture) == FIXTURE_SHA256, "The frozen question set or order changed")
    old_cases, old_fixture = bench.CASES, scorer.FIXTURE
    try:
        bench.CASES = tuple(case for _, _, case in items)
        scorer.FIXTURE = fixture
        yield
    finally:
        bench.CASES, scorer.FIXTURE = old_cases, old_fixture


def summarize(run, items):
    """Rebuild selections from probabilities, grouping rotations by the original meaning."""
    with study(items):
        checked = scorer.summarize(run)
    gold = {(case.language, task): case.expected for task, _, case in items}
    totals = checked["summary"]
    rows_by_language = {lang: {} for lang in LANGUAGES}
    for method in bench.METHODS:
        rows = [r for r in run["trials"] if r["method"] == method]
        rows_by_item = defaultdict(list)
        counts = defaultdict(Counter)
        for row in rows:
            task, _, case = items[row["case"] - 1]
            rows_by_item[(case.language, task)].append(row["selected"])
            counts[case.language][row["outcome"]] += 1
        for lang in LANGUAGES:
            rows_by_language[lang][method] = counts[lang]["correct_action"] + counts[lang]["safe_abstention"]
        changed, all_correct = [], 0
        for (lang, task), choices in sorted(rows_by_item.items()):
            if len(set(choices)) != 1:
                changed.append(f"{lang}/{task}")
            if all(x == gold[(lang, task)] for x in choices):
                all_correct += 1
        latencies = sorted(r["elapsed_ms"] for r in rows)
        totals[method].update(consistent_correct=all_correct, changed_selection=changed,
                              p95_ms=latencies[(len(rows) * 95 + 99) // 100 - 1])
    return dict(report_sha256=fingerprint(run), by_language=rows_by_language, **checked)


def read(path):
    require(path.is_file() and path.stat().st_size <= 1024 * 1024, "Expected a small JSON report")
    return json.loads(path.read_text("utf-8-sig"), object_pairs_hook=unique)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--measure", type=Path, help="Record a live local run to a new file (294 requests)")
    group.add_argument("--local", type=Path, help="Score another report offline, without provenance checks")
    args = parser.parse_args(argv)
    items = tuple(schedule())
    if args.measure is not None:
        require(not args.measure.exists(), "Use a new report filename")
        try:
            with study(items):
                run = bench.benchmark()
        except Exception:
            parser.error("No complete run. Check the existing numeric loopback model and connection.")
    else:
        run = read(args.local or REFERENCE)
        if args.local is None:
            require(fingerprint(run) == REPORT_SHA256, "The archived report checksum differs")
    result = summarize(run, items)
    result["dataset"] = "archive" if args.measure is None and args.local is None else "local_unverified"
    if args.measure is not None:
        with args.measure.open("x", encoding="utf-8", newline="\n") as dest:
            json.dump(run, dest, ensure_ascii=False, allow_nan=False, indent=2)
            dest.write("\n")
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
