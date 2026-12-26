"""Local success-label evidence. Never expose the observed text in a receipt."""
from .anchors import normalized
from .targets import visible


REASONS = ("invalid_frame", "stale_frame", "invalid_scan", "incomplete", "truncated_label",
           "ambiguous", "low_confidence", "stream_changed")


def uncertain(item, reason):
    return dict(item, matched=False, status="uncertain", reason=reason)


def evaluate(goal, scan, source, head, *, windows=False, region=None):
    # UI Automation queries live controls and has no captured frame of its own.
    # OCR must identify the actual pixels it read, never a later stats sample.
    if not isinstance(scan, dict):
        scan = {}
    frame = head if source == "controls" else scan.get("frame")
    item = dict(matched=False, matches=0, source=source, frame=None, status="not_observed")
    if type(frame) is not int or frame < 1:
        return uncertain(item, "invalid_frame")
    item["frame"] = frame
    if type(head) is not int or frame < head:
        return uncertain(item, "stale_frame")
    rows = scan.get("targets")
    if not isinstance(rows, list) or not all(
            isinstance(r, dict) and isinstance(r.get("label"), str) and r["label"].strip()
            and isinstance(r.get("role", ""), str) for r in rows):
        return uncertain(item, "invalid_scan")
    # stream.cpp can silently drop OCR lines after 400. Count before UIA
    # wrapper deduplication, independent of any later inspect display limit.
    incomplete = (scan.get("incomplete", False) is not False or scan.get("truncated", False) is not False
                  or scan.get("complete", True) is not True
                  or ("count" in scan and (type(scan["count"]) is not int or scan["count"] != len(rows)))
                  or (windows and len(rows) >= 400))
    wanted = normalized(goal)
    if source == "controls" and any(not visible([r]) for r in rows):
        return uncertain(item, "invalid_scan")
    candidates = visible(rows, region) if source == "controls" else rows
    hits = [r for r in candidates if normalized(r["label"]) == wanted]
    item["matches"] = len(hits)
    if incomplete:
        return uncertain(item, "incomplete")
    # Native labels are limited in UTF-16 code units, before normalization.
    limit = 200 if source == "controls" else 120
    for row in rows:
        text = row["label"]
        if (wanted.startswith(normalized(text)) and (row.get("truncated") or
                windows and len(text.encode("utf-16-le", "surrogatepass")) >= 2 * limit)):
            return uncertain(item, "truncated_label")
    if not hits:
        return item
    if len(hits) > 1:
        return uncertain(item, "ambiguous")
    # Tesseract reports the weakest word. Windows OCR/UIA has no score.
    confidence = hits[0].get("confidence", 100 if windows else None)
    if type(confidence) not in (int, float) or not 50 <= confidence <= 100:
        return uncertain(item, "low_confidence")
    return dict(item, matched=True, status="verified")


def bound(item, start, latest, after):
    """Keep the original window and generation, including for background observers."""
    if any(start.get(k) is None or latest.get(k) != start[k] for k in ("window", "generation", "bounds")):
        return uncertain(item, "stream_changed")
    first, last, frame = start.get("frames"), latest.get("frames"), item.get("frame")
    if not all(type(n) is int for n in (first, last, frame)):
        return uncertain(item, "invalid_frame")
    if frame <= after or not first <= frame <= last:
        return uncertain(item, "stale_frame")
    return item


def _status(item):
    """Validate the combination, including receipts from older workers."""
    if not isinstance(item, dict) or item.get("source") not in ("controls", "ocr"):
        return None
    count, hit = item.get("matches"), item.get("matched")
    if type(count) is not int or count < 0 or type(hit) is not bool:
        return None
    if hit and ("reason" in item or item.get("truncated", False) is not False
                or item.get("incomplete", False) is not False or item.get("complete", True) is not True):
        return None
    if "status" not in item:
        if hit is not (count == 1):
            return None
        return "verified" if hit else "uncertain" if count else "not_observed"
    status = item["status"]
    if status == "uncertain" and not hit:
        if (item.get("reason") == "ambiguous" and count < 2
                or item.get("reason") == "low_confidence" and count != 1):
            return None
        return status
    if status == "verified" and hit and count == 1:
        return status
    if status == "not_observed" and not hit and count == 0 and "reason" not in item:
        return status
    return None


def feedback(item, after, head, reported, latest):
    """Only copy label-free fields from a fresh, internally consistent reply."""
    status = _status(item)
    frame = item.get("frame") if status else None
    if (not all(type(n) is int for n in (after, head, frame, reported, latest))
            or not 0 <= after < frame or not head <= frame <= reported <= latest):
        raise ValueError("Ungültige Zielprüfung.")
    proof = {key: item[key] for key in ("matched", "matches", "source", "frame")}
    if "status" in item:
        proof["status"] = status
        if status == "uncertain" and item.get("reason") in REASONS:
            proof["reason"] = item["reason"]
    state = {"verified": "matched", "not_observed": "not_found",
             "uncertain": "ambiguous" if proof["matches"] > 1 else "uncertain"}
    return proof, state[status]


def confirmed(result):
    """A separate control-loop goal cannot override an inconclusive observation."""
    if result.get("timed_out", False) is not False or result.get("stopped"):
        return False
    info = result.get("feedback", {})
    if not isinstance(info, dict) or info.get("state", "matched") != "matched":
        return False
    if "verification" not in result:
        return result.get("stop") == "goal"
    item = result["verification"]
    if _status(item) != "verified":
        return False
    if "status" not in item and "frame" not in item and "after_frame" not in info:
        return True
    frame, after = item.get("frame"), info.get("after_frame", 0)
    stream = result.get("stream", {})
    latest = stream.get("frames", frame) if isinstance(stream, dict) else None
    return all(type(n) is int for n in (frame, after, latest)) and 0 <= after < frame <= latest
