"""Balanced speed and accuracy trial using a single local decision service.

No windows, keystrokes, inference services or model processes are launched.
Use a configured text-choice endpoint or import run() with your own trusted
synchronous chooser. Run on a machine where the service can handle 16 requests.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import random
from statistics import median
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
ITEMS = ROOT / "benchmarks/fixtures/text-actions.json"
WIDTHS = (1, 2, 4, 8, 16)
SEED = 410
SCHEMA = 1


def schedules():
    """Ten Williams sequences balance position and first-order carry-over."""
    rows = [tuple(WIDTHS[(offset + i) % 5] for i in [0, 1, 4, 2, 3]) for offset in range(5)]
    return rows + [row[::-1] for row in rows]


def items():
    data = json.loads(ITEMS.read_text("utf8"))
    if (data["schema"] != SCHEMA or len(data["cases"]) != 16
            or any(len(set(c["options"])) != 5 or c["answer"] not in range(5) for c in data["cases"])):
        raise ValueError("Check the fixture")
    return data


def run(choose, *, model, transport, progress=lambda _: None):
    data = items()
    cases, question = data["cases"], data["question"]
    rng = random.Random(SEED)

    def send(i, barrier):
        case = cases[i]
        if barrier is not None:
            barrier.wait(timeout=20)
        start = time.perf_counter_ns()
        try:
            index = choose(case["context"], question, case["options"])
            if type(index) is not int or index not in range(len(case["options"])):
                raise ValueError("Malformed answer")
            status = "ok" if index == case["answer"] else "wrong"
        except Exception as error:
            status = type(error).__name__
            index = None
        return start, time.perf_counter_ns(), i, index, status

    rows = []
    for i in range(3):
        if send(i, None)[3] is None:
            raise RuntimeError("The configured local chooser did not answer a warm-up.")
    with ThreadPoolExecutor(max_workers=16) as pool:
        for block, condition in enumerate(schedules()):
            order = list(range(16))
            rng.shuffle(order)
            for width in condition:
                raw = []
                first = time.perf_counter_ns()
                for j in range(0, len(order), width):
                    gate = threading.Barrier(width)
                    pending = [pool.submit(send, i, gate) for i in order[j:j + width]]
                    raw.extend(f.result() for f in pending)
                last = time.perf_counter_ns()
                measurements = [[i, answer, status, (s - first) // 1000, (e - first) // 1000]
                                for s, e, i, answer, status in raw]
                row = dict(block=block, width=width, elapsed_us=(last-first)//1000, calls=measurements)
                rows.append(row)
                progress(row)
    return dict(schema=SCHEMA, model=model, transport=transport, seed=SEED, warmup=3,
                fixture="benchmarks/fixtures/text-actions.json",
                columns=["case_zero_based", "choice_zero_based", "status", "start_us", "end_us"], rows=rows)


def statistics(doc):
    """Report warm service round trips. Count errors in the denominator."""
    if doc.get("schema") != SCHEMA or doc["seed"] != SEED or doc["warmup"] != 3:
        raise ValueError("Unexpected trial format")
    expected = [(i, w) for i, sequence in enumerate(schedules()) for w in sequence]
    if [(r["block"], r["width"]) for r in doc["rows"]] != expected:
        raise ValueError("Incomplete or reordered trial")
    cases = items()["cases"]
    out = []
    for width in WIDTHS:
        blocks = [r for r in doc["rows"] if r["width"] == width]
        times, first, drain = [], [], []
        elapsed = correct = errors = 0
        for row in blocks:
            calls = row["calls"]
            if sorted(r[0] for r in calls) != list(range(16)):
                raise ValueError("Each block must include all sixteen cases")
            elapsed += row["elapsed_us"]
            for i, answer, status, a, b in calls:
                if not 0 <= a <= b <= row["elapsed_us"]:
                    raise ValueError("Invalid client clock")
                good = type(answer) is int and answer == cases[i]["answer"]
                if good != (status == "ok"):
                    raise ValueError("Incorrect score")
                times.append((b-a) / 1000)
                correct += good
                errors += answer is None
            previous = 0
            for j in range(0, len(calls), width):
                group = calls[j:j+width]
                start = min(r[3] for r in group)
                if start < previous:
                    raise ValueError("Batches overlap")
                first.append((min(r[4] for r in group)-start)/1000)
                previous = max(r[4] for r in group)
                drain.append((previous-start)/1000)
        out.append(dict(width=width, calls=len(times), correct=correct, errors=errors,
                        p50_ms=round(median(times), 2), p95_ms=round(sorted(times)[math.ceil(.95*len(times))-1], 2),
                        first_ms=round(median(first), 2), drain_ms=round(median(drain), 2),
                        answered_per_s=round((len(times)-errors) * 1e6 / elapsed, 3)))
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="perform 803 synthetic local choices and save their timings")
    mode.add_argument("--read", type=Path, help="offline summary of a previous trial")
    args = parser.parse_args()
    if args.read:
        report = json.loads(args.read.read_text("utf8"))
    else:
        if args.out.exists():
            parser.error("Choose a new output file.")
        sys.path.insert(0, str(ROOT / "scripts"))
        from skydive_pipeline.config import Settings
        from skydive_pipeline.text_choice import choose
        from skydive_pipeline.connection import local_decider
        cfg = Settings.load()
        ep = cfg.decision
        if cfg.decision_mode != "model" or not local_decider(ep):
            parser.error("Select an active, local text-choice endpoint.")
        def ask(context, question, options):
            return choose(ep, context, question, options, keys=list("ABCDE"))["choice_index"]
        report = run(ask, model=ep.model, transport="SkyUse text_choice")
        with args.out.open("x", encoding="utf-8") as file:
            json.dump(report, file, ensure_ascii=False, indent=1)
    print(json.dumps(statistics(report), indent=2))


if __name__ == "__main__":
    main()
