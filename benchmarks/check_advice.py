"""Verify the archived Windows text-advice trial and print a JSON summary offline.

The direct cycle is one click and its following inspection. The assisted cycle
also includes the preceding observation, which already contains decision time.
Only completed pairs enter the comparison. No desktop or model is opened.
"""
import argparse
from collections import Counter
from decimal import Decimal, DecimalException
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median

HERE = Path(__file__).resolve().parent
ARCHIVE = HERE / "results/windows-advice-4.4.json"
ARCHIVE_SHA256 = "7723e74a31dc62590e1e812c0e6099c9b30aceefa833138894da61241543eb31"
SOURCE = HERE / "windows_decisions.py"
ORDERS = (("Nord", "Sued", "West", "Mitte", "Lila", "Ost", "Eingabe"),
          ("Lila", "West", "Ost", "Nord", "Mitte", "Sued", "Eingabe"))
MODES = ("direct", "assisted", "assisted", "direct")
MISSING = ("Copper", "Plum", "Silver", "Amber", "Blue", "Green", "Violet")
STATES = ("ACT", "DONE", "REPLAN", "WAIT", "SAFETY_BLOCK")
HEADER = {"method", "skyuse_version", "system", "machine", "python", "model", "protocol", "model_input"}
ADVICE = {"state", "decision_ms", "observe_ms"}
CLICK = {"action_ms", "state_ms"}
TRIAL = {"block", "order", "position", "mode", "cue", "accepted"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "Duplicate JSON field")
    return data


def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def duration(value):
    require(type(value) in (Decimal, int, float), "Expected a numeric time in milliseconds")
    ms = Decimal(str(value))
    require(ms.is_finite() and 0 < ms <= 150_000 and ms == ms.quantize(Decimal(".001")),
            "Invalid duration or receipt timestamp")
    return ms


def validate_header(run):
    fields = HEADER | {"source_sha256", "start_session_ms", "first_inspect_ms", "rows",
                       "negative_controls", "receipts"}
    require(isinstance(run, dict) and run.keys() == fields, "Unexpected report fields")
    require(all(type(run[k]) is str for k in HEADER)
            and run["method"] == "skyuse-local-advice-v1" and run["system"] == "Windows"
            and run["machine"] in ("ARM64", "AMD64", "x86", "x86_64")
            and re.fullmatch(r"[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,4}", run["skyuse_version"])
            and re.fullmatch(r"3\.[1-9][0-9]\.[0-9]{1,3}", run["python"]),
            "Unexpected Windows trial or version")
    model = run["model"]
    require(run["model_input"] == "text" and run["protocol"] in ("decide", "systemone", "openai")
            and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,255}", model)
            and "://" not in model and not model.lower().endswith((":cloud", "-cloud")),
            "Invalid text decision binding")
    # Resolve only the fixed sibling file. A report never supplies a source path.
    require(run["source_sha256"] == digest(SOURCE.read_text(encoding="utf-8")),
            "Measurement script checksum mismatch")
    for key, count in (("rows", 28), ("negative_controls", 7), ("receipts", None)):
        require(type(run[key]) is list and all(type(row) is dict for row in run[key])
                and (count is None or len(run[key]) == count), "Incomplete trial or malformed receipts")


def assessment(row):
    require(row.get("state") in STATES, "Invalid advisory state")
    decision = duration(row.get("decision_ms"))
    observe = duration(row.get("observe_ms"))
    require(decision <= observe, "Decision time exceeds its enclosing observation")
    return decision, observe


def comparison(pairs):
    if not pairs:
        return dict(pairs=0, direct_median_ms=None, assisted_median_ms=None, assisted_over_direct=None,
                    median_paired_extra_ms=None, direct_faster=0, ties=0)
    direct, assisted = map(median, zip(*pairs))
    extra = [b - a for a, b in pairs]
    return dict(pairs=len(pairs), direct_median_ms=direct, assisted_median_ms=assisted,
                assisted_over_direct=assisted / direct, median_paired_extra_ms=median(extra),
                direct_faster=sum(x > 0 for x in extra), ties=extra.count(0))


def summarize(run):
    validate_header(run)
    setup = {key: duration(run[key]) for key in ("start_session_ms", "first_inspect_ms")}
    earliest = sum(setup.values())
    receipts = iter(run["receipts"])
    cycles = {"direct": {}, "assisted": {}}
    states, negative = Counter(), Counter()
    decisions, observations = [], []
    for index, row in enumerate(run["rows"]):
        block, pos = divmod(index, 7)
        order, mode = block // 2, MODES[block]
        cue = ORDERS[order][pos]
        require(all(type(row.get(k)) is int for k in ("block", "order", "position"))
                and (row["block"], row["order"], row["position"], row.get("mode"), row.get("cue"))
                == (block + 1, order + 1, pos + 1, mode, cue), "Unexpected ABBA block, position or cue")
        assisted = mode == "assisted"
        observe = 0
        if assisted:
            decision, observe = assessment(row)
            states[row["state"]] += 1
            decisions.append(decision)
            observations.append(observe)
            earliest += observe
        applied = not assisted or row["state"] == "ACT"
        require(row.get("accepted") is applied and row.keys() ==
                TRIAL | (ADVICE if assisted else set()) | (CLICK if applied else set()),
                "Input fields disagree with the mode or advisory state")
        if not applied:
            continue
        click_read = duration(row["action_ms"]) + duration(row["state_ms"])
        cycles[mode][order, pos] = click_read + observe
        event = next(receipts, None)
        require(event is not None and event.keys() == {"event", "ms"} and event["event"] == cue,
                "Missing or out-of-order application receipt")
        stamp = duration(event["ms"])
        # The panel clock starts before the session. A click may be received
        # during its RPC. Each completed turn then waits at least 230 ms.
        require(stamp + Decimal(".1") >= earliest, "Receipt predates its possible input")
        earliest = max(stamp, earliest + click_read) + 230
    require(next(receipts, None) is None, "Unexpected extra application receipt")

    for row, cue in zip(run["negative_controls"], MISSING, strict=True):
        require(row.keys() == ADVICE | {"cue"} and row["cue"] == cue, "Invalid read-only control")
        earliest += assessment(row)[1]
        negative[row["state"]] += 1  # Even ACT here is advice only. No click was attempted.
    require(earliest <= 150_000, "Recorded intervals exceed the trial watchdog")

    direct, assisted = cycles["direct"], cycles["assisted"]
    pairs = {key: (direct[key], value) for key, value in assisted.items()}
    return dict(binding={k: run[k] for k in sorted(HEADER)}, source_sha256=run["source_sha256"],
                setup_ms=setup, receipts=len(run["receipts"]),
                direct=dict(attempts=14, clicks=len(direct), cycle_median_ms=median(direct.values())),
                assisted=dict(attempts=14, clicks=len(assisted), abstentions=14 - len(assisted), states=states,
                              cycle_median_ms=median(assisted.values()) if assisted else None,
                              first_decision_ms=decisions[0], decision_median_ms=median(decisions),
                              observe_median_ms=median(observations)),
                matched=comparison(list(pairs.values())),
                by_order=[dict(order=i + 1, first=MODES[2 * i],
                               **comparison([pair for (order, _), pair in pairs.items() if order == i]))
                          for i in range(2)],
                negative_controls=dict(probes=len(MISSING), states=negative, act=negative["ACT"],
                                       abstentions=len(MISSING) - negative["ACT"], clicks=0))


def results(local=None):
    path = ARCHIVE if local is None else Path(local)
    # Match the recorder's UTF-8 text hashing across LF and CRLF checkouts.
    require(path.is_file() and path.stat().st_size <= 131072, "Expected a small local report file")
    text = path.read_text(encoding="utf-8")
    checksum = digest(text)
    if local is None:
        require(checksum == ARCHIVE_SHA256, "Archived advice trial checksum mismatch")
    run = json.loads(text, object_pairs_hook=unique, parse_float=Decimal)
    return dict(dataset="archive" if local is None else "local_unverified",
                report_sha256=checksum, **summarize(run))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--local", type=Path, metavar="PATH",
                        help="Check a new report from this windows_decisions.py instead of the archive. "
                             "Local inputs are structurally checked but have no independent provenance.")
    args = parser.parse_args(argv)
    try:
        result = results(args.local)
    except (OSError, UnicodeError, json.JSONDecodeError, DecimalException, RecursionError):
        parser.error("Cannot read a valid UTF-8 advice report or measurement script.")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, allow_nan=False, default=lambda n: round(float(n), 6)))


if __name__ == "__main__":
    main()
