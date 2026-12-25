"""Read the check suite for an exact release commit. Never tag or publish here."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPO = "adrianweidig/sky_use"
WORKFLOW = ".github/workflows/compatibility.yml"
OS = ("macos-26", "macos-26-intel", "ubuntu-latest", "windows-latest")
CHECKS = frozenset(["Python 3.13 on " + name for name in OS] + ["Attest the tested SkyUse archive"])


def validate(revision: str, run: dict, jobs: list[dict], main: str) -> None:
    if not re.fullmatch(r"[a-f0-9]{40}", revision) or main != revision:
        raise ValueError("The publish candidate must be the current main commit")
    fields = {
        "head_sha": revision,
        "head_branch": "main",
        "event": "push",
        "path": WORKFLOW,
        "status": "completed",
        "conclusion": "success",
    }
    if run.get("repository", {}).get("full_name") != REPO or any(
        run.get(k) != v for k, v in fields.items()
    ):
        raise ValueError("The official compatibility workflow has not passed on this commit")
    if len(jobs) != len(CHECKS) or {job.get("name") for job in jobs} != CHECKS:
        raise ValueError("The release needs the complete matrix and provenance job")
    for job in jobs:
        if (job.get("head_sha") != revision or job.get("status") != "completed"
                or job.get("conclusion") != "success"):
            raise ValueError("Every job must pass on this commit")


def gh(path: str) -> dict:
    response = subprocess.run(["gh", "api", "repos/" + REPO + "/" + path], check=True,
                              stdout=subprocess.PIPE, timeout=60, cwd=ROOT)
    return json.loads(response.stdout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=int, help="Portable compatibility run ID on main")
    args = parser.parse_args()
    if args.run_id <= 0:
        parser.error("Provide a positive workflow run ID")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT).decode().strip()
    if subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT):
        raise ValueError("Use a clean checkout before preparing a release")
    key = f"actions/runs/{args.run_id}"
    info = gh(key)
    jobs = gh(key + "/jobs?filter=latest&per_page=100")
    if jobs["total_count"] != len(jobs["jobs"]):
        raise ValueError("Unexpected pagination in job list")
    validate(revision, info, jobs["jobs"], gh("git/ref/heads/main")["object"]["sha"])
    print(f"Release checks passed on {revision}. Download and verify the attested files for run {args.run_id}.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"Release blocked. {error}")
