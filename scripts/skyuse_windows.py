"""Choose an explicit window without starting the planner or reading its contents."""
import argparse
import json
from pathlib import Path
import re
import sys


def _for_app(app_id, invoke):
    from skydive_pipeline import learning
    try:
        allowed, shared = learning.window_binding(app_id)
    except (OSError, ValueError, KeyError):
        return {"windows": [], "reason": "index_changed"}
    if not allowed:
        return {"windows": [], "reason": "no_binding"}
    # Do not infer identity from a document title, a learned nickname, or
    # an executable basename shared by different installations.
    if allowed == shared:
        return {"windows": [], "reason": "ambiguous"}
    data = invoke("skydive_windows", {"query": "", "titles": False})
    if data.get("error"):
        return {"windows": [], "error": "Die sichtbaren Fenster konnten nicht ermittelt werden."}
    found = []
    ambiguous = False
    for win in data.get("windows", []):
        name = win.get("app")
        if not isinstance(name, str) or name.casefold() not in allowed:
            continue
        if name.casefold() in shared:
            ambiguous = True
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
    return {"windows": [], "reason": "ambiguous" if ambiguous else "not_visible"}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="skyuse windows", allow_abbrev=False)
    parser.add_argument("query", nargs="?")
    parser.add_argument("--titles", action="store_true", help="Include window titles, which may contain private data.")
    parser.add_argument("--app-id", help="Filter by an exact local learn find ID, without titles or launch.")
    args = parser.parse_args(argv)
    if args.app_id is not None and (args.query is not None or args.titles or not re.fullmatch(
            r"[0-9a-f]{16}", args.app_id)):
        parser.error("--app-id takes one exact local identifier, without query or --titles")
    import skytools
    if args.app_id:
        data = _for_app(args.app_id, skytools.invoke)
    else:
        data = skytools.invoke("skydive_windows", {"query": args.query or "", "titles": args.titles})
    print(json.dumps(data, ensure_ascii=False, indent=2))
    return int("error" in data)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
