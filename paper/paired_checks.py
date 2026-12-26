"""Recheck the two Windows panel studies separately with Python 3.10+.

Run python -I -B paper/paired_checks.py [--release 4.4.0] offline.
Add --require-source-commit to require the original 4.4 Git objects locally.
Verification status goes to stderr, leaving the JSON statistics independent of
the current checkout. No Git objects are downloaded.
One cycle sums an action call and its following state read. Setup, gaps and
deliberation are excluded. The two text entries are summarized separately.
"""
import argparse
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys

HERE = Path(__file__).resolve().parent
FILES = {"3.2.0": "data/desktop.json", "4.4.0": "data/desktop-4.4.json"}
COMMIT = "e7f4bb19aa067e451f44dffd2cf17d71b023403b"
DATA_SHA256 = "a5a0e983ff8e717caae0720d3ca5d599598af097f411116d97ae913c189dba22"
# Keep these independent of the manifest and the editable working tree.
SOURCES = {
    "test/desktop_panel.py": "d9cd814b3d314670e64c8b89c6beb3e379a5dad32faa7845b98b1f93577c14bd",
    "test/desktop_sk.py": "6aae67855382e996cf433b4eeb79d32750623d1b03f3a39014a1491b13988fa7",
    "scripts/skytools.py": "6ad30e34d7413b6679dbf298d51a792d0139a42d9f6ba4973865c0112c3c3ef7",
    "scripts/engine.py": "77b8369b45b93eeaa01bd6af42b734e40c21b28e1225e4c5734b56a7c63881c6",
    "scripts/sky.py": "cd7625bf06781895535b66cea3c92a001b9a04c0d59a56e3e545b84045fdb0bc",
}
STIMULI = (("Nord", "Sued", "West", "Mitte", "Lila", "Ost", "Eingabe", "Text A"),
           ("Lila", "West", "Ost", "Nord", "Mitte", "Sued", "Eingabe", "Text B"))


def archived(name):
    # Match the normalized line endings used by reproduce.py on every OS.
    text = (HERE / name).read_text(encoding="utf-8")
    digest = sha256(text.encode("utf-8")).hexdigest()
    lines = (HERE / "data.sha256").read_text(encoding="utf-8").splitlines()
    if ([s for s in lines if s.endswith("  " + name)] != [digest + "  " + name]
            or name == FILES["4.4.0"] and digest != DATA_SHA256):
        raise ValueError(f"Archive checksum mismatch for {name}")
    return json.loads(text)


def check_sources(sources):
    """Validate the five recorded hashes even when no code is available."""
    if not isinstance(sources, dict) or set(sources) != set(SOURCES):
        raise ValueError("Unexpected set of measured sources")
    for name, digest in SOURCES.items():
        if digest != sources[name]:
            raise ValueError(f"Measured source checksum mismatch for {name}")


def _git_object(kind, ref):
    """Read an unfiltered local object. Disable lazy fetching and replacement refs."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="", GIT_NO_REPLACE_OBJECTS="1",
               GIT_TERMINAL_PROMPT="0", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    try:
        return subprocess.run(
            ["git", "--git-dir=.git", "cat-file", kind, ref], cwd=HERE.parent, env=env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=True, timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def source_status(*, require_commit=False):
    """Check original blobs where available. Never hash a path from the dataset."""
    if (HERE.parent / ".git").exists() and _git_object("-t", COMMIT) == b"commit\n":
        complete = True
        for name, digest in SOURCES.items():
            blob = _git_object("blob", COMMIT + ":" + name)
            if blob is None:
                complete = False
            elif sha256(blob).hexdigest() != digest:
                raise ValueError(f"Original Git source checksum mismatch for {name}")
        if complete:
            return f"Verified 5/5 original source files at Git commit {COMMIT}."
    missing = f"Original Git commit {COMMIT} or its blobs unavailable locally."
    if require_commit:
        raise ValueError(missing)
    # Source ZIPs can still contain the exact measured files. Normalize Git CRLF.
    matched = 0
    for name, digest in SOURCES.items():
        try:
            text = (HERE.parent / name).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            continue
        matched += sha256(text.encode("utf-8")).hexdigest() == digest
    result = ("All 5 working-tree files match the recorded hashes." if matched == len(SOURCES)
              else f"Original sources not verified. {matched}/5 working-tree files match.")
    return missing + " " + result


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


def results(release="3.2.0", *, require_source_commit=False):
    data = report(archived(FILES[release]), release)
    if release == "4.4.0":
        print("4.4.0 dataset SHA-256 verified. All 5 recorded source hashes match the published values.",
              file=sys.stderr)
        print(source_status(require_commit=require_source_commit), file=sys.stderr)
    elif require_source_commit:
        raise ValueError("Source commit verification applies only to 4.4.0")
    return data


def as_number(value):
    if not isinstance(value, Decimal):
        raise TypeError("Expected a decimal measurement")
    return float(round(value, 6))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", choices=FILES, help="Omit to report both studies independently.")
    parser.add_argument("--require-source-commit", action="store_true",
                        help="Require all five original 4.4.0 source files in local Git history.")
    args = parser.parse_args()
    try:
        if args.release:
            value = results(args.release, require_source_commit=args.require_source_commit)
        else:
            value = {key: results(key, require_source_commit=args.require_source_commit and key == "4.4.0")
                     for key in FILES}
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(value, indent=2, default=as_number, allow_nan=False))
