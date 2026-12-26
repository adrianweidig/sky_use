"""Replay the Spanish missing-speed case after changing the policy. Offline by default."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import selection as study
from check_semantic import bench, fingerprint, require, unique

ARCHIVE = HERE / "spanish.json"
SHA = "28207878c37374cba9e378209e6b99524ce66360de5c0ec76d6e447ce531dbe9"
TRANSFER = "081cb0b6229efaa82407caa2d5d5d9f7437f912a2256c9fbde16f521e75a28b7"


def original():
    raw = json.loads((HERE.parent / "v44/windows-transfer.json").read_text("utf-8"),
                     object_pairs_hook=unique)
    require(fingerprint(raw) == TRANSFER, "Unexpected source data")
    row = raw["cases"][102]
    require(row["case"] == 103 and row["language"] == "es" and row["expected"] is None,
            "Expected the original missing target")
    return bench.Case(row["kind"], "es", row["goal"], tuple(row["labels"]), None)


def measure(case):
    from skydive_pipeline.config import Settings
    from skydive_pipeline.connection import ASUS_CHECKPOINT
    from skydive_pipeline.task import Task

    require(bench.__version__ == "4.5.0", "Use the measured version")
    settings = Settings.load()
    ep, minimum, margin = before = bench._binding()
    require((settings.decision, settings.min_confidence, settings.min_margin) == before,
            "Local connection changed")
    result = study.record(Task("Compare synthetic labels only.", settings), case)
    require(before == bench._binding(), "Local connection changed")
    return dict(case=103, source=TRANSFER, min_confidence=minimum, min_margin=margin,
                model=ASUS_CHECKPOINT if getattr(ep, "checkpoint", None) == ASUS_CHECKPOINT else "custom-local",
                version=bench.__version__, trial=result)


def validate(run, case):
    fields = {"case", "source", "version", "model", "min_confidence", "min_margin", "trial"}
    require(type(run) is dict and set(run) == fields and type(run["case"]) is int
            and run["case"] == 103 and run["source"] == TRANSFER and run["version"] == "4.5.0"
            and run["model"] in ("custom-local", "nvidia/NVIDIA-Nemotron-3.5-Decision-8B-NVFP4")
            and study.probability(run["min_confidence"]) and study.probability(run["min_margin"]),
            "Unexpected regression data")
    row = run["trial"]
    require(type(row) is dict and set(row) == {"elapsed_ms", "index", "reason", "requests"}
            and type(row["elapsed_ms"]) in (int, float) and 0 < row["elapsed_ms"] < 1e9
            and row["elapsed_ms"] == round(row["elapsed_ms"], 6), "Invalid recorded trial")
    return study.evaluate(case, "suggest", row, run["min_confidence"], run["min_margin"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--measure", metavar="NEW.json", type=Path)
    args = parser.parse_args()
    case = original()
    if args.measure:
        require(not args.measure.exists(), "Use a new report filename")
        try:
            run = measure(case)
        except Exception:
            parser.error("Incomplete run. Check the existing local text-choice service.")
    else:
        run = json.loads(ARCHIVE.read_text("utf-8"), object_pairs_hook=unique)
        require(fingerprint(run) == SHA, "Recorded regression report changed")
    outcome = validate(run, case)
    if args.measure:
        with args.measure.open("x", encoding="utf-8", newline="\n") as dest:
            json.dump(run, dest, allow_nan=False, indent=2)
            dest.write("\n")
    print(json.dumps(dict(dataset="local_unverified" if args.measure else "archive",
                          checksum=fingerprint(run), outcome=outcome, **run), allow_nan=False))


if __name__ == "__main__":
    main()
