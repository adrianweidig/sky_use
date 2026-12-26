"""Recheck the two Windows panel studies separately with Python 3.10+.

Run python -I -B paper/paired_checks.py [--release 4.4.0] at the measured revision.
One cycle sums an action call and its following state read. Setup, gaps and
deliberation are excluded. The two text entries are summarized separately.
"""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

HERE = Path(__file__).resolve().parent
FILES = {"3.2.0": "data/desktop.json", "4.4.0": "data/desktop-4.4.json"}
SOURCES = ("test/desktop_panel.py", "test/desktop_sk.py", "scripts/skytools.py",
           "scripts/engine.py", "scripts/sky.py")
STIMULI = (("Nord", "Sued", "West", "Mitte", "Lila", "Ost", "Eingabe", "Text A"),
           ("Lila", "West", "Ost", "Nord", "Mitte", "Sued", "Eingabe", "Text B"))


def archived(name):
    # Match the normalized line endings used by reproduce.py on every OS.
    text = (HERE / name).read_text(encoding="utf-8")
    signature = sha256(text.encode("utf-8")).hexdigest() + "  " + name
    if signature not in (HERE / "data.sha256").read_text(encoding="utf-8").splitlines():
        raise ValueError(f"Archive checksum mismatch for {name}")
    return json.loads(text)


def check_sources(sources):
    # Never resolve file names supplied by a measurement.
    if not isinstance(sources, dict) or set(sources) != set(SOURCES):
        raise ValueError("Unexpected set of measured sources")
    for name in SOURCES:
        text = (HERE.parent / name).read_text(encoding="utf-8")
        if sha256(text.encode("utf-8")).hexdigest() != sources[name]:
            raise ValueError(f"Measured source checksum mismatch for {name}")


def duration(value):
    if type(value) not in (int, float, Decimal):
        raise ValueError("Expected a numeric duration")
    ms = Decimal(str(value))
    if not ms.is_finite() or ms <= 0:
        raise ValueError("Expected a finite positive duration")
    return ms


def measurements(run):
    if run.get("order") != ["CU1", "SK1", "SK2", "CU2"]:
        raise ValueError("Unexpected client order")
    cu, sk = run["cu"].get("rows"), run["sk"].get("rows")
    if not all(isinstance(rows, list) for rows in (cu, sk, run.get("receipts"))):
        raise ValueError("Missing actions or receipts")
    expected = [event for phase in run["order"] for event in STIMULI[int(phase[-1]) - 1]]
    previous = 0
    for label, receipt in zip(expected, run["receipts"], strict=True):
        if not isinstance(receipt, dict):
            raise ValueError("Invalid panel receipt")
        stamp = duration(receipt.get("ms"))
        if receipt.get("event") != label or stamp <= previous:
            raise ValueError("Missing or out-of-order panel receipts")
        previous = stamp

    groups = {k + suffix: [] for k in ("click", "type") for suffix in ("", "_read", "_cycle")}
    positions = ((i, j, label) for i, block in enumerate(STIMULI, 1)
                 for j, label in enumerate(block, 1))
    for (block, pos, label), a, b in zip(positions, cu, sk, strict=True):
        kind = "click" if pos <= 7 else "type"
        for row, flag in ((a, "readback"), (b, "accepted")):
            if (not isinstance(row, dict) or row.get(flag) is not True
                    or row.get("event") != label or row.get("kind") != kind
                    or type(row.get("block")) is not int or type(row.get("position")) is not int
                    or (row["block"], row["position"]) != (block, pos)):
                raise ValueError("Unmatched action, position or acknowledgment")
        ca, sa = (duration(row.get("action_ms")) for row in (a, b))
        cr, sr = (duration(row.get("state_ms")) for row in (a, b))
        groups[kind].append((block, label, ca, sa))
        groups[kind + "_read"].append((block, label, cr, sr))
        groups[kind + "_cycle"].append((block, label, ca + cr, sa + sr))
    return groups


def paired_clicks(run):
    return measurements(run)["click_cycle"]


def summary(pairs):
    c_times, s_times = [p[2] for p in pairs], [p[3] for p in pairs]
    cu, sk = median(c_times), median(s_times)
    savings = [c - s for _, _, c, s in pairs]
    return dict(
        pairs=len(pairs), skyuse_faster=sum(d > 0 for d in savings), ties=savings.count(0),
        cu_range_ms=[min(c_times), max(c_times)], sk_range_ms=[min(s_times), max(s_times)],
        cu_median_ms=cu, sk_median_ms=sk, ratio_of_medians_cu_over_sk=cu / sk,
        reduction_of_medians_pct=100 * (1 - sk / cu),
        median_paired_saving_ms=median(savings),
        median_paired_reduction_pct=median(100 * (1 - s / c) for _, _, c, s in pairs),
        median_paired_ratio_cu_over_sk=median(c / s for _, _, c, s in pairs),
        smallest_paired_saving_ms=min(savings), largest_paired_saving_ms=max(savings),
    )


def report(run, release):
    client = "Computer Use" if release == "3.2.0" else "Codex Windows Computer Use @oai/sky"
    if (release not in FILES or not all(isinstance(run.get(t), dict) for t in ("cu", "sk"))
            or run["sk"].get("version") != release or run["cu"].get("version") != "26.1218.51550"
            or run["sk"].get("client") != "SkyUse MCP" or run["cu"].get("client") != client):
        raise ValueError("Wrong client generation")
    if any("setup_ms" not in run[t] for t in ("cu", "sk")):
        raise ValueError("Missing setup metadata")
    setup = {t: run[t]["setup_ms"] for t in ("cu", "sk")}
    if not isinstance(setup["sk"], dict) or set(setup["sk"]) != {"lookup", "activate_session", "inspect"}:
        raise ValueError("Incomplete SkyUse setup")
    if release == "4.4.0":
        platform = run.get("platform")
        if (setup["cu"] is not None or not isinstance(platform, dict)
                or platform.get("arch") != "ARM64" or platform.get("os") != "Windows 11"):
            raise ValueError("Unexpected platform or setup for 4.4")
        check_sources(run.get("sources"))
    else:
        if not isinstance(setup["cu"], dict) or not setup["cu"]:
            raise ValueError("Missing historical Computer Use setup")
        platform = archived("data/platform.json")["platform"]
    for row in setup.values():
        if row is not None:
            for value in row.values():
                duration(value)
    groups = measurements(run)
    pairs = groups["click_cycle"]
    # Drop both observations of a control together, preserving the two orders.
    controls = {p[1] for p in pairs}
    omitted = [summary([p for p in pairs if p[1] != control]) for control in controls]
    sensitivity = {key: [min(s[key] for s in omitted), max(s[key] for s in omitted)]
                   for key in ("ratio_of_medians_cu_over_sk", "median_paired_saving_ms",
                               "median_paired_reduction_pct")}
    return dict(
        date=run["date"], platform=platform, setup_ms=setup,
        cu=run["cu"]["client"] + " " + run["cu"]["version"], sk="SkyUse MCP " + release,
        operation="Click call plus following state read", order=run["order"],
        panel_receipts=len(run["receipts"]), excluded_text_pairs=len(groups["type_cycle"]),
        pooled=summary(pairs), cu_first=summary(pairs[:7]), sk_first=summary(pairs[7:]),
        click=summary(groups["click"]), read_after_click=summary(groups["click_read"]),
        text=summary(groups["type"]), read_after_text=summary(groups["type_read"]),
        text_cycle=summary(groups["type_cycle"]),
        leave_one_control_out_ranges=sensitivity,
        limits=("One host, two dependent blocks. Order, time and load are confounded. "
                "Sensitivity ranges are descriptive only. " +
                ("CU1 overlapped other inference (paper/desktop.tex)." if release == "3.2.0"
                 else "CU setup was not timed.")),
    )


def results(release="3.2.0"):
    return report(archived(FILES[release]), release)


def as_number(value):
    if not isinstance(value, Decimal):
        raise TypeError("Expected a decimal measurement")
    return float(round(value, 6))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", choices=FILES, help="Omit to report both studies independently.")
    release = parser.parse_args().release
    value = results(release) if release else {key: results(key) for key in FILES}
    print(json.dumps(value, indent=2, default=as_number, allow_nan=False))
