"""Choose an explicit window without starting the planner or reading its contents."""
import argparse
import json
from pathlib import Path
import re
import sys
import time


def _for_app(app_id, invoke):
    from skydive_pipeline import learning
    try:
        matches, reason = learning.window_binding(app_id)
    except (OSError, ValueError, KeyError):
        return {"windows": [], "reason": "index_changed"}
    if not matches:
        return {"windows": [], "reason": reason}
    data = invoke("skyuse_windows", {"query": "", "titles": False})
    if data.get("error"):
        return {"windows": [], "error": "Die sichtbaren Fenster konnten nicht ermittelt werden."}
    found = []
    for win in data.get("windows", []):
        name = win.get("app")
        if not isinstance(name, str) or not name or not matches(win):
            continue
        bounds = win.get("bounds")
        if (not isinstance(bounds, (list, tuple)) or len(bounds)!=4
                or not all(type(p) is int for p in bounds) or min(bounds[2:]) < 8
                or tuple(bounds[2:]) == (8, 8)
                or not re.fullmatch(r"[1-9][0-9]{0,19}\.[1-9][0-9]{0,19}", str(win.get("window","")))):
            continue
        flags = {k:win[k] for k in ("active","foreground") if isinstance(win.get(k),bool)}
        found.append(dict(window=win["window"],app=name,bounds=list(bounds),**flags))
    if found:
        return {"windows": found, "matched_by": "local_app_index"}
    return {"windows": [], "reason": "not_visible"}


def after_launch(receipt, app_id, timeout_ms, invoke, *, session=None):
    """Observe a requested launch. No relaunch, capture, focus change or input here."""
    if receipt.get("launched") is not True or receipt.get("error"):
        return receipt
    started = time.monotonic()
    deadline = started + timeout_ms / 1000
    result = dict(receipt, windows=[], window_state="not_visible", verified=False,
                  next="Check visible windows again before input. Do not repeat the launch.")
    delay = .010
    try:
        while True:
            found = _for_app(app_id, invoke)
            # The window query runs outside the worker. A stop during launch
            # must take precedence over a successful discovery.
            if session:
                status = invoke("skyuse_status", {"session": session})
                if status.get("error") or status.get("stopped") or status.get("requires_user_resume"):
                    result.update(window_state="interrupted", check_effect_before_retry=True,
                                  next="Session interrupted. Do not focus, send input or repeat the launch.")
                    if status.get("requires_user_resume"):
                        result["requires_user_resume"] = True
                    break
            if found.get("error"):
                result["window_state"] = "lookup_failed"
                break
            if found["windows"]:
                single = len(found["windows"]) == 1
                result.update(found, window_state="visible" if single else "multiple",
                              next=("Check the returned window before input. " if single else
                                    "Select the intended window before input. ") + "Do not repeat the launch.")
                break
            result["window_state"] = found["reason"]
            left = deadline - time.monotonic()
            if found["reason"] != "not_visible" or left <= 0:
                break
            time.sleep(min(delay, left))
            delay = min(.060, delay * 1.5)
    except Exception:
        # A failed observation cannot turn an already sent launch into a
        # retryable error. No exception details or unrelated titles leave here.
        result.update(window_state="lookup_failed", check_effect_before_retry=True)
    result["window_wait_ms"] = round(1000 * (time.monotonic() - started), 1)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(prog="skyuse windows", allow_abbrev=False)
    parser.add_argument("query", nargs="?")
    parser.add_argument("--titles", action="store_true", help="Include window titles, which may contain private data.")
    parser.add_argument("--screens", action="store_true", help="List monitor and desktop geometry without capturing pixels.")
    parser.add_argument("--app-id", help="Filter by an exact local learn find ID, without titles or launch.")
    args = parser.parse_args(argv)
    if args.screens:
        if args.query is not None or args.titles or args.app_id:
            parser.error("--screens cannot filter app windows")
        from skydive_pipeline.desktop_source import list_sources
        print(json.dumps({"screens": list_sources()}, ensure_ascii=True))
        return 0
    if args.app_id is not None and (args.query is not None or args.titles or not re.fullmatch(
            r"[0-9a-f]{16}", args.app_id)):
        parser.error("--app-id takes one exact local identifier, without query or --titles")
    import skytools
    if args.app_id:
        data = _for_app(args.app_id, skytools.invoke)
    else:
        data = skytools.invoke("skyuse_windows", {"query": args.query or "", "titles": args.titles})
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return int("error" in data)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
