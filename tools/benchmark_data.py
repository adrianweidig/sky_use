"""Return paired milliseconds from the three public archives, in trial order."""
from decimal import Decimal
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "benchmarks/results"
_old_paths = sys.path[:]
sys.path[:0] = [str(ROOT / "paper"), str(ROOT / "benchmarks")]
try:
    import paired_checks
    import check_advice
    import check_semantic
finally:
    sys.path[:] = _old_paths


def choices():
    """Separate text-only test. Includes correct abstentions in the outcome."""
    return check_semantic.results(release="4.6.1")["summary"]


def _click():
    # The paper stores Codex first and checks the archive, positions and receipts.
    run = paired_checks.archived("data/desktop-4.4.json")
    return [(float(sk), float(cu)) for _, _, cu, sk in paired_checks.paired_clicks(run)]


def _advice():
    text = check_advice.ARCHIVE.read_text(encoding="utf-8")
    if check_advice.digest(text) != check_advice.ARCHIVE_SHA256:
        raise ValueError("Archived advice trial checksum mismatch")
    run = json.loads(text, object_pairs_hook=check_advice.unique, parse_float=Decimal)
    # The existing checker validates every ABBA position, cue and application receipt.
    if check_advice.summarize(run)["matched"]["pairs"] != 14:
        raise ValueError("Expected 14 completed advice pairs")
    cycles = {"direct": {}, "assisted": {}}
    for row in run["rows"]:
        key = row["order"], row["position"], row["cue"]
        # observe_ms already includes decision_ms.
        cycles[row["mode"]][key] = row["action_ms"] + row["state_ms"] + row.get("observe_ms", 0)
    return [(float(ms), float(cycles["assisted"][key])) for key, ms in cycles["direct"].items()]


def _speech(reader, sequential):
    if (reader["mode"], sequential["mode"]) != ("reader", "sequential"):
        raise ValueError("Unexpected spoken question modes")
    for field in ("skyuse", "os", "machine", "python", "voice_revision", "stt"):
        if reader[field] != sequential[field]:
            raise ValueError(f"Different speech settings for {field}")
    pairs, seen = [], set()
    # Two questions per language and voice. Keep the separate rephrasing trial out.
    plan = ((slot, lang) for slot in ("M5", "F5") for lang in ("de", "en", "es", "fr", "it", "pt")
            for _ in range(2))
    for expected, a, b in zip(plan, reader["trials"], sequential["trials"], strict=True):
        if ((a["slot"], a["language"]) != expected or
                any(a[k] != b[k] for k in ("slot", "language", "prompt", "expected"))):
            raise ValueError("Mismatched or reordered spoken question")
        digest = a["pcm_sha256"]
        if (not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest)
                or digest != b["pcm_sha256"] or digest in seen):
            raise ValueError("Invalid, different or duplicate PCM hash")
        seen.add(digest)
        pairs.append(tuple(float(paired_checks.duration(row["ready_ms"])) for row in (a, b)))
    return pairs


def series() -> dict[str, list[tuple[float, float]]]:
    """Compare SkyUse/Codex, direct/assisted and reader/sequential respectively."""
    reader, sequential = (json.loads((RESULTS / f"spoken-{key}-4.6.1.json").read_bytes(),
                                     object_pairs_hook=check_advice.unique)
                          for key in ("reader", "questions"))
    return {"click": _click(), "advice": _advice(), "speech": _speech(reader, sequential)}
