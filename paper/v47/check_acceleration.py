"""Reproduce the numeric rows of Appendix L from synthetic timing records."""
from collections import Counter
import json
from math import isfinite
from pathlib import Path
from statistics import median, quantiles

ROOT = Path(__file__).resolve().parent


def require(ok, label):
    if not ok:
        raise ValueError(f"Inconsistent acceleration records for {label}")


def timings(values, n):
    require(len(values) == n and all(type(t) in (float, int) and isfinite(t) and t > 0
                                     for t in values), "timings")
    return f"{median(values):.2f}", f"{quantiles(values, n=100, method='inclusive')[94]:.2f}"


def check(data, tex):
    require(data["synthetic"] is True and data["live_input"] is False
            and data["gpu_fallback"] is False, "scope")
    require(data["wake_columns"] == ["signal", "reference_class", "stock",
                                     "cpu_contiguous", "guarded_dla"], "route order")
    rows = []
    tails = []
    for label, key, count, repeats in (("Two detectors", "combined", 48, 1),
                                      ("One detector", "single", 64, 3),
                                      ("One with graphics load", "single_loaded", 64, 3)):
        samples = data["wake_ms"][key]
        n = count * repeats
        require(Counter(row[0] for row in samples) == Counter({i: repeats for i in range(count)}),
                f"{key} repetitions")
        require(all(len(s) == 5 and s[1] in (0, 1, 2) for s in samples), "wake row")
        if key == "combined":
            require(Counter(s[1] for s in samples) == {0: 32, 1: 16}, "combined matches")
        cols = [timings([s[i] for s in samples], n) for i in (2, 3, 4)]
        delta = [s[3] - s[4] for s in samples]
        wins = sum(d > 0 for d in delta)
        rows.append([label, str(n), *[c[0] for c in cols], f"{wins}/{n}"])
        tails.append([label, *[c[1] for c in cols]])
        require(f"{median(delta):.2f}~ms" in tex, "paired savings")
        if key == "combined":
            gap = median(s[3] for s in samples) - median(s[4] for s in samples)
            require(f"{gap:.2f}~ms" in tex and wins * 2 == n, "combined difference")
    counts = data["checks"]
    pilot = counts["unguarded_labels"]
    require(len(pilot) == 22 and sum(a != b for a, b in pilot) == 10, "unguarded pilot")
    require([counts[k] for k in ("guarded_regular", "guarded_margin", "margin_rechecks",
                                 "guarded_additional", "disagreements", "combined_disagreements",
                                 "fallback_passed")] == [64, 22, 22, 208, 0, 0, 10], "agreement")
    rows += tails
    expected = [(n, load) for n in (12, 36) for load in (False, True)]
    require([(r["controls"], r["load"]) for r in data["search_ms"]] == expected, "search cases")
    for case in data["search_ms"]:
        require(case["size"] == ([640, 384] if case["controls"] == 12 else [1024, 640]), "size")
        medians = []
        for key in ("native_cpu", "d3d11_fused", "dla_fp16", "dla_fp32"):
            route = case["routes"][key]
            require(route["verified"] == 64 and route["exact_masks"] == 128, key)
            medians.append(timings(route["ms"], 64)[0])
        require(min(map(float, medians[:2])) < min(map(float, medians[2:])), "route selection")
        rows.append([str(case["controls"]), "Added" if case["load"] else "Idle", *medians])
    observed = [line.rstrip(" \\").split(" & ") for line in tex.splitlines()
                if " & " in line and not line.startswith(("Task & ", "Controls & "))]
    require(rows == observed, "tables L1, L2, L3")
    print("Appendix L verified: 432 wake trials, 1,024 searches, 2,048 mask comparisons.")


if __name__ == "__main__":
    check(json.loads((ROOT / "acceleration.json").read_bytes()),
          (ROOT.parent / "acceleration.tex").read_text(encoding="utf-8"))
