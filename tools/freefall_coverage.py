"""Cross-check every issue row, status and local evidence path without a network."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path, PurePosixPath
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import freefall_history

STATES = {"tested", "partial", "review", "documented", "external"}
FIELDS = {"id", "area", "feature", "criterion", "status", "note", "files", "tests"}


def validate(log, coverage, root: Path) -> dict:
    if (coverage.get("schema") != 1 or coverage.get("base") != log["base"]
            or coverage.get("tip") != log["tip"]):
        raise ValueError("Coverage must refer to the recorded import")
    rows = coverage.get("issues")
    if not isinstance(rows, list) or [r.get("id") for r in rows] != sorted(map(int, log["issues"])):
        raise ValueError("Coverage requires one row per issue, in order")
    root = root.resolve()
    paths = set()
    for r in rows:
        number = r["id"]
        if (type(number) is not int or set(r) != FIELDS or r["status"] not in STATES
                or not re.fullmatch(r"[a-z]+", r["area"])):
            raise ValueError(f"Bad issue fields on #{number}")
        for key in ("feature", "criterion", "note"):
            s = r[key]
            if not isinstance(s, str) or not s.strip() or len(s) > 1600 or not s.isprintable():
                raise ValueError(f"Check {key} on #{number}")
        if not r["files"] or (r["status"] == "tested" and not r["tests"]):
            raise ValueError(f"Missing evidence for #{number}")
        for key in ("files", "tests"):
            names = r[key]
            if not isinstance(names, list) or len(set(names)) != len(names):
                raise ValueError(f"Duplicate or invalid list on #{number}")
            for name in names:
                item = PurePosixPath(name)
                path = root / item
                if (item.is_absolute() or ".." in item.parts or "\\" in name or ":" in name
                        or name != item.as_posix() or name.startswith(".git/")
                        or not path.resolve().is_relative_to(root) or not path.is_file()):
                    raise ValueError(f"Missing or invalid evidence for #{number} in {key}: {name}")
                paths.add(name)
    return dict(issues=len(rows), statuses=dict(Counter(r["status"] for r in rows)),
                evidence_paths=len(paths), checks=len({n for r in rows for n in r["tests"]}))


def main():
    data = ROOT / "docs/data"
    log = json.loads((data / "freefall-import.json").read_bytes())
    summary = freefall_history.validate(log)
    counts = validate(log, json.loads((data / "freefall-coverage.json").read_bytes()), ROOT)
    print(json.dumps({**counts, "revisions": summary["revisions"]}, sort_keys=True))


if __name__ == "__main__":
    main()
