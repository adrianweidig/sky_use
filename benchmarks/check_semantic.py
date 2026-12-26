"""Recheck the three text-choice routes offline and print JSON. No model or desktop access.

By default check the original 4.4.0 study. Use --release 4.6.1 to check the
repeat on the same cases. Both archives have a canonical JSON checksum.
Use --local PATH for a new SkyUse decision benchmark JSON with the same cases.
Local results can contain errors or abstentions and have no independent provenance.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from skydive_pipeline import decision_benchmark as bench

ARCHIVE = HERE / "results/windows-semantic-4.4.json"
ARCHIVE_SHA256 = "553119eb04b43ec8f36318bebadfda8932f5db9d8c9454e9efab10492417165d"


def archives():
    return {
        "4.4.0": (ARCHIVE, ARCHIVE_SHA256),
        "4.6.1": (HERE / "results/windows-semantic-4.6.1.json",
                  "320895f8b977ba2b99108d53cde43652fe4e90fbdf45e60e3b7f742ffbcf027f"),
    }


FIXTURE = dict(cases=[dict(case=i, **c._asdict()) for i, c in enumerate(bench.CASES, 1)],
               question=bench.QUESTION, keys=bench.KEYS, last_option=bench.NONE, orders=bench.ORDERS)
ROW = {"case", "method", "elapsed_ms", "outcome", "selected"}
REQUEST = {"model_request", "repeated_prompt", "raw_choice", "probabilities", "threshold_passed"}
METADATA = {"method", "skyuse_version", "fixture_sha256", "model", "checkpoint", "protocol",
            "min_confidence", "min_margin", "first_inference", "summary", "trials", "scope",
            "timing", "repetition"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "Duplicate JSON field")
    return data


def fingerprint(value):
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode("utf-8")).hexdigest()


def probability(value):
    return type(value) in (float, int) and 0 <= value <= 1


def check_inputs(run):
    require(type(run) is dict and run.keys() == METADATA | FIXTURE.keys()
            and run["method"] == bench.METHOD, "Unexpected decision report format")
    fixture = {k: run[k] for k in FIXTURE}
    require(fingerprint(fixture) == run["fixture_sha256"] == fingerprint(FIXTURE),
            "Cases, prompt, options, order or fixture checksum changed")
    require(all(type(run[k]) is str and 0 < len(run[k]) <= 512
                for k in ("skyuse_version", "model", "protocol", "scope", "timing", "repetition"))
            and re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", run["skyuse_version"])
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+/-]{0,255}", run["model"])
            and run["protocol"] in ("decide", "systemone", "openai")
            and run["checkpoint"] in (None, "nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4")
            and probability(run["min_confidence"]) and probability(run["min_margin"]),
            "Invalid version, model metadata or thresholds")
    require(type(run["trials"]) is list and len(run["trials"]) == len(bench.CASES) * len(bench.METHODS),
            "Expected all cases on all three routes")


def selection(row, case, minimum, margin):
    # Mirror text_choice.choose and decision.trusted_choice without importing
    # transport, settings or their third-party dependencies.
    raw, scores = row["raw_choice"], row["probabilities"]
    require(raw in bench.KEYS and type(scores) is dict and scores.keys() == set(bench.KEYS)
            and all(probability(v) for v in scores.values())
            and math.isclose(sum(scores[k] for k in bench.KEYS), 1., abs_tol=.001),
            "Invalid probability vector")
    best, second = sorted(scores.values(), reverse=True)[:2]
    require(scores[raw] == best, "Reported raw choice is not a maximum")
    passed = best >= minimum and best > second and best - second >= margin
    require(row["threshold_passed"] is passed, "Confidence or margin result disagrees with scores")
    return case.labels[bench.KEYS.index(raw)] if passed and raw != "NONE" else None


def summarize(run):
    check_inputs(run)
    routes = {method: [] for method in bench.METHODS}
    requests = []
    trials = iter(run["trials"])
    for number, case in enumerate(bench.CASES, 1):
        seen = False
        order = bench.ORDERS[(number - 1) % len(bench.ORDERS)]
        for method in order:
            row = next(trials)
            selected = None if method == "model" else bench._exact(case)
            requested = method != "exact" and selected is None
            require(type(row) is dict and row.keys() == (ROW | REQUEST if requested else ROW)
                    and type(row["case"]) is int and row["case"] == number and row["method"] == method,
                    "Wrong trial order or request fields")
            ms = row["elapsed_ms"]
            require(type(ms) in (int, float) and 0 < ms <= (2**63 - 1) / 1e6 and ms == round(ms, 6),
                    "Expected a positive route duration at nanosecond resolution")
            if requested:
                require(type(row["model_request"]) is int and row["model_request"] == len(requests) + 1
                        and row["repeated_prompt"] is seen, "Wrong request number or repetition flag")
                selected = selection(row, case, run["min_confidence"], run["min_margin"])
                requests.append(row)
                seen = True
            if selected is None:
                outcome = "safe_abstention" if case.expected is None else "missed_target"
            else:
                outcome = "correct_action" if selected == case.expected else "wrong_action"
            require(row["selected"] == selected and row["outcome"] == outcome,
                    "Selection or outcome disagrees with the trial")
            routes[method].append(row)

    first = {k: requests[0][k] for k in ("case", "method", "elapsed_ms")}
    require(fingerprint(first) == fingerprint(run["first_inference"]), "Wrong first inference")
    totals = {m: bench._summary(rows) for m, rows in routes.items()}
    require(fingerprint(totals) == fingerprint(run["summary"]), "Reported route totals or medians differ")
    # A median of two integer nanosecond counts can contain a half nanosecond.
    for method, result in totals.items():
        result["median_ms"] = round(result["median_ms"], 7)
        result["total_ms"] = sum(round(r["elapsed_ms"] * 1e6) for r in routes[method]) / 1e6
    kinds = Counter(c.kind for c in bench.CASES)
    breakdown = {}
    for kind in kinds:
        breakdown[kind] = {}
        for method, rows in routes.items():
            subset = [r for r in rows if bench.CASES[r["case"] - 1].kind == kind]
            breakdown[kind][method] = Counter(r["outcome"] for r in subset)
    return dict(method=bench.METHOD, skyuse_version=run["skyuse_version"], fixture_sha256=run["fixture_sha256"],
                case_counts=kinds, languages=Counter(c.language for c in bench.CASES), trials=len(run["trials"]),
                model_calls=len(requests), repeated_calls=sum(r["repeated_prompt"] for r in requests),
                first_inference=first, summary=totals, outcomes_by_class=breakdown)


def results(local=None, *, release=None):
    require(local is None or release is None, "Select a local file or a published release")
    if local is None:
        release = "4.4.0" if release is None else release
        published = archives()
        require(release in published, "Unknown published release")
        path, expected = published[release]
    else:
        path = Path(local)
    require(path.is_file() and path.stat().st_size <= 262144, "Expected a small decision benchmark JSON file")
    run = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique)
    checksum = fingerprint(run)
    if local is None:
        require(checksum == expected, "Archived decision report checksum mismatch")
        require(run["skyuse_version"] == release, "Wrong release in decision report")
    return dict(dataset="archive" if local is None else "local_unverified",
                report_sha256=checksum, **summarize(run))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--release", choices=archives(), help="Select an archived report (default 4.4.0).")
    source.add_argument("--local", type=Path, metavar="PATH",
                        help="Validate a report saved from skyuse benchmark --decision --json.")
    args = parser.parse_args(argv)
    try:
        result = results(args.local, release=args.release)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        parser.error("Cannot read a valid UTF-8 benchmark report.")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
