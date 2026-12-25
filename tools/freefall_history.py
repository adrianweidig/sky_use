"""Verify the frozen, one-time Freefall merge without checking any branch out.

The public ledger contains Git identifiers and counts only. No PR body, diffs,
author identities or run-time configuration are needed for verification.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys

LEDGER = Path(__file__).resolve().parents[1] / "docs" / "data" / "freefall-import.json"
SOURCE = "https://github.com/walidboulanouar/freefall"
OID = re.compile(r"[0-9a-f]{40}\Z")
STATES = {"OPEN", "MERGED", "CLOSED", "EARLIER", "REF_ONLY"}


def validate(doc):
    if doc.get("schema") != 1 or doc.get("source") != SOURCE:
        raise ValueError("Unrecognised ledger format or origin")
    issues, entries = doc["issues"], doc["merges"]
    if not isinstance(issues, dict) or not entries or not isinstance(entries, list):
        raise ValueError("Invalid issue or merge list")
    if any(not re.fullmatch(r"[1-9][0-9]*", key) or state not in {"OPEN", "CLOSED"}
           for key, state in issues.items()):
        raise ValueError("Invalid issue entry")
    previous, seen = doc["base"], set()
    if not OID.fullmatch(previous):
        raise ValueError("Invalid base revision")
    current = set()
    for pos, entry in enumerate(entries, 1):
        number = entry["id"]
        if (type(number) is not int or number < 1 or str(number) in issues
                or entry["state"] not in STATES or type(entry["draft"]) is not bool
                or any(not OID.fullmatch(entry[k]) for k in ("head", "merge", "tree"))
                or any(type(entry[k]) is not int or entry[k] < 0 for k in ("files", "conflicts"))
                or any(str(n) not in issues for n in entry["closes"])):
            raise ValueError(f"Bad entry at position {pos}")
        if (number, entry["head"]) in seen or entry["merge"] == previous:
            raise ValueError(f"Duplicate at position {pos}")
        if entry["state"] != "EARLIER":
            if number in current:
                raise ValueError(f"More than one primary head for #{number}")
            current.add(number)
        seen.add((number, entry["head"]))
        previous = entry["merge"]
    if current != {n for n, _ in seen}:
        raise ValueError("An earlier revision has no current entry")
    if (previous, entries[-1]["tree"]) != (doc["tip"], doc["tree"]):
        raise ValueError("Final commit or tree does not match the recorded tip")
    return {
        "issues": dict(Counter(issues.values())),
        "unique_pull_numbers": len(current),
        "revisions": len(entries),
        "upstream_states": dict(Counter(e["state"] for e in entries)),
        "drafts": sum(e["draft"] for e in entries),
        "reported_conflict_paths": sum(e["conflicts"] for e in entries),
        "merges_reporting_conflicts": sum(e["conflicts"] > 0 for e in entries),
        "final_tree": doc["tree"],
    }


def check_graph(source: Path, doc: dict):
    """Match both parents and the resulting tree for each original merge."""
    validate(doc)
    rows = subprocess.run([
        "git", "--no-replace-objects", "-C", str(source), "log",
        "--first-parent", "--no-show-signature", "--format=%H %T %P",
        f"{doc['base']}..{doc['tip']}", "--",
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout.decode("ascii").splitlines()
    if len(rows) != len(doc["merges"]):
        raise ValueError("History length does not match the ledger")
    parent = doc["base"]
    for entry, row in zip(doc["merges"], reversed(rows)):
        if row.split() != [entry["merge"], entry["tree"], parent, entry["head"]]:
            raise ValueError(f"Graph mismatch at #{entry['id']}")
        parent = entry["merge"]
    return len(rows)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source", type=Path, help="Local Git repository holding the complete import history")
    args = cli.parse_args(argv)
    try:
        doc = json.loads(LEDGER.read_text(encoding="utf-8"))
        report = validate(doc)
        report["verified_merge_commits"] = check_graph(args.source, doc) if args.source else None
        print(json.dumps(report, indent=2))
    except subprocess.CalledProcessError:
        print("Original Git objects are required for --source. Use no argument to check the ledger alone.", file=sys.stderr)
        return 2
    except (OSError, KeyError, TypeError, ValueError) as exc:
        print(f"Invalid import: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
