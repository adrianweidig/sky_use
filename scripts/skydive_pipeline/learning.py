"""Opt-in local application index. Does not read documents, activity or screen data."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from difflib import SequenceMatcher
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import unicodedata

from . import app_inventory, ownership

MAX_BYTES = 16 * 1024 * 1024
KINDS = {"windows_aumid", "windows_exe", "mac_bundle", "linux_desktop", "installed"}
ITEM = re.compile(r"[0-9a-f]{16}")
INVALID = "The application index is invalid. Clear it explicitly, then scan again."


def path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    folder = base / "SkyUse" / "learning"
    file = folder / "apps.json"
    if not base.is_absolute() or any(
        p.is_symlink() or getattr(p, "is_junction", lambda: False)() for p in (folder.parent, folder, file)
    ) or not folder.resolve().is_relative_to(base.resolve()):
        raise ValueError("The application index requires a local user directory.")
    return file


def _check(st):
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_size > MAX_BYTES or
            (os.name == "posix" and (st.st_uid != os.getuid() or st.st_mode & 0o077))):
        raise ValueError(INVALID)


@contextmanager
def _edit():
    # Keep one empty coordination file. Concurrent scans, launches and clears
    # cannot resurrect an index that has been deleted in another client.
    file = path()
    file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = file.with_name("edit.lock")
    if lock.is_symlink():
        raise ValueError(INVALID)
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        _check(os.fstat(fd))
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("The application index is in use. Wait for the current edit.") from None
        yield file
    finally:
        os.close(fd)


def _save(file, data):
    raw = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    if len(raw) > MAX_BYTES:
        raise ValueError("Too many applications for the local index.")
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as out:
            tmp = Path(out.name)
            out.write(raw)
            out.flush()
            os.fsync(out.fileno())
        tmp.replace(file)
        _load.cache_clear()
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def _normal(value):
    clean = unicodedata.normalize("NFKD", value.casefold().strip().removesuffix(".exe"))
    clean = "".join(c for c in clean if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w+#]+|_", " ", clean).split())


def _id(kind, target, name, exec_id=None):
    key = target or name
    if kind != "linux_desktop":
        key = key.casefold()
    elif exec_id is not None:
        key += "\0" + exec_id
    return hashlib.sha256((kind + "\0" + key).encode()).hexdigest()[:16]


def _label(value, limit=200):
    return (isinstance(value, str) and value.isprintable() and 0 < len(value) <= limit and
            bool(value.strip()) and not any(c in value for c in "/\\"))


def _validate(data):
    if (type(data) is not dict or data.get("schema") != 1 or data.get("platform") != sys.platform
            or not isinstance(data.get("items"), dict) or not isinstance(data.get("warnings"), list)
            or not all(isinstance(s, str) and re.fullmatch(r"[a-z_]{1,60}", s) for s in data["warnings"])):
        raise ValueError(INVALID)
    datetime.fromisoformat(data["updated_at"])
    for key, r in data["items"].items():
        if (not isinstance(r, dict) or r["kind"] not in KINDS or not _label(r["name"])
                or not isinstance(r["target"], str) or len(r["target"]) > 32767 or "\0" in r["target"]
                or bool(r["target"]) == (r["kind"] == "installed")
                or any(not isinstance(r[k], list) or not all(_label(a) for a in r[k]) for k in ("aliases", "learned"))
                or type(r["uses"]) is not int or not 0 <= r["uses"] <= 1_000_000
                or ("exec_id" in r and (r["kind"] != "linux_desktop"
                                        or not re.fullmatch(r"[a-f0-9]{64}", r["exec_id"])))
                or key != _id(r["kind"], r["target"], r["name"], r.get("exec_id"))):
            raise ValueError(INVALID)


@lru_cache(maxsize=1)
def _load(file, stamp):
    try:
        with file.open("rb") as f:
            _check(os.fstat(f.fileno()))
            raw = f.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError(INVALID)
        data = json.loads(raw)
        _validate(data)
    except (TypeError, ValueError, KeyError, RecursionError):
        raise ValueError(INVALID) from None
    exact, search = {}, []
    for key, row in data["items"].items():
        names = tuple(dict.fromkeys(filter(None, map(_normal, (row["name"], *row["aliases"], *row["learned"])))))
        for text in names:
            exact.setdefault(text, set()).add(key)
        search.append((key, names))
    return data, exact, search


def _index():
    file = path()
    try:
        st = file.lstat()
    except FileNotFoundError:
        _load.cache_clear()
        return {"items": {}, "updated_at": None, "warnings": []}, {}, []
    _check(st)
    return _load(file, (st.st_ino, st.st_mtime_ns, st.st_size))


def _launchable(row):
    # Older Linux indexes know only a desktop file and a basename. Read them
    # for search, but require a new scan before accepting a launch.
    return bool(row["target"]) and (row["kind"] != "linux_desktop" or "exec_id" in row)


def _summary(data):
    items = data["items"]
    warnings = list(data["warnings"])
    if any(row["kind"] == "linux_desktop" and "exec_id" not in row for row in items.values()):
        warnings.append("linux_rescan_required")
    return dict(enabled=data["updated_at"] is not None, apps=len(items),
                launchable=sum(_launchable(row) for row in items.values()),
                aliases=sum(len(row["learned"]) for row in items.values()),
                updated_at=data["updated_at"], warnings=warnings)


def status():
    return _summary(_index()[0])


def scan():
    with _edit() as file:
        old = _index()[0]["items"]
        rows, warnings = app_inventory.inventory()
        if not rows and warnings:
            raise RuntimeError("No application source was available. Previous index kept.")
        items = {}
        for row in rows:
            name, kind, target = row["name"], row["kind"], row["target"]
            binding = {"exec_id": row["exec_id"]} if kind == "linux_desktop" else {}
            key = _id(kind, target, name, **binding)
            prior = old.get(key, {})
            items[key] = dict(name=name, kind=kind, target=target, aliases=row["aliases"],
                              learned=prior.get("learned", []), uses=prior.get("uses", 0), **binding)
        data = dict(schema=1, platform=sys.platform, updated_at=datetime.now(timezone.utc).isoformat(),
                    items=items, warnings=warnings)
        _validate(data)
        _save(file, data)
        return dict(_summary(data), added=len(items.keys() - old.keys()), removed=len(old.keys() - items.keys()))


def _rank(q, name):
    if q == name:
        return 100
    words = name.split()
    if q in words:
        return 94
    if q.replace(" ", "") == name.replace(" ", ""):
        return 93
    if name.startswith(q):
        return 90
    if len(q) >= 2 and q == "".join(w[0] for w in words):
        return 87
    if all(any(w.startswith(part) for w in words) for part in q.split()):
        return 85
    return 78 if len(q) >= 3 and q in name else 0


def find(query, limit=5):
    if not _label(query, 96) or not (q := _normal(query)) or type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Use a short application name and a result limit of 1 to 10.")
    data, exact, search = _index()
    items = data["items"]
    if q in exact:
        ranked = [(100, key) for key in exact[q]]
    else:
        ranked = [(max((_rank(q, n) for n in names), default=0), key) for key, names in search]
        ranked = [pair for pair in ranked if pair[0]]
        if not ranked and len(q) >= 4:
            for key, names in search:
                # A typo is a suggestion, never a unique, actionable match.
                similar = (SequenceMatcher(None, q, s, autojunk=False).ratio()
                           for n in names for s in {n, *n.split()} if abs(len(q) - len(s)) <= 2)
                score = max(similar, default=0)
                if score >= 0.78:
                    ranked.append((int(75 * score), key))
    ranked.sort(key=lambda pair: (-pair[0], not _launchable(items[pair[1]]), -items[pair[1]]["uses"],
                                  items[pair[1]]["name"].casefold(), pair[1]))
    matches = [dict(id=key, name=items[key]["name"], launchable=_launchable(items[key]), score=score)
               for score, key in ranked[:limit]]
    unique = bool(matches and matches[0]["score"] >= 90 and
                  (len(ranked) == 1 or ranked[0][0] > ranked[1][0]))
    return dict(_summary(data), matches=matches, unique=unique)


def browse(offset=0, limit=10):
    """Local, alphabetical pages for Studio and the CLI. Never exposed as an MCP dump."""
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Use a nonnegative offset and a page size of 1 to 50.")
    data = _index()[0]
    items = data["items"]
    keys = sorted(items, key=lambda key: (_normal(items[key]["name"]), key))
    matches = [dict(id=key, name=items[key]["name"], launchable=_launchable(items[key]))
               for key in keys[offset:offset+limit]]
    return dict(_summary(data), matches=matches, offset=offset, more=offset+limit < len(keys))


def _get(item):
    if not isinstance(item, str) or not ITEM.fullmatch(item):
        raise ValueError("Select the exact identifier returned by learn find.")
    data, exact, _ = _index()
    if item not in data["items"]:
        raise ValueError("This application is unknown or has been removed. Refresh the index.")
    return data, exact, data["items"][item]


def _process_names(row):
    """Names that describe a running app independently of its open document."""
    if row["kind"] == "windows_exe":
        from pathlib import PureWindowsPath
        exe = PureWindowsPath(row["target"]).name.casefold()
        return {exe} if exe.endswith(".exe") else set()
    if row["kind"] in ("linux_desktop", "mac_bundle"):
        return {name.casefold() for name in (row["name"], *row["aliases"]) if name}
    return set()


def window_binding(item):
    """Return a local predicate and, if unavailable, a reason suitable for Studio."""
    data, _, row = _get(item)
    if not _launchable(row):
        return None, "no_binding"
    kind, target = row["kind"], row["target"]
    if kind == "windows_aumid":
        def exact_package(win):
            return app_inventory.matches_window(win.get("window"), kind, target)
        return exact_package, None
    allowed = _process_names(row)
    if not allowed:
        return None, "no_binding"
    for key, other in data["items"].items():
        if key != item:
            allowed.difference_update(_process_names(other))
    if not allowed:
        return None, "ambiguous"

    def matches(win):
        name = win.get("app")
        if not isinstance(name, str) or name.casefold() not in allowed:
            return False
        return kind != "windows_exe" or app_inventory.matches_window(win.get("window"), kind, target)
    return matches, None


def window_hint(result, query, lookup, *, titles=False):
    """Resolve a missing, explicitly named app locally, without auto-launch."""
    if not query or result.get("windows") != [] or result.get("error"):
        return result
    try:
        found = find(query, limit=3)
        if not found["matches"]:
            return result
        top = found["matches"][0]
        if found["unique"] and top["score"] == 100:
            matches, _ = window_binding(top["id"])
            if matches:
                rows = [w for w in lookup(titles=titles) if matches(w)]
                if rows:
                    return dict(windows=rows, matched_by="local_app_index")
        return dict(result, installed_matches=found["matches"], unique=found["unique"],
                    next="To open the requested app, give skydive_apps its exact id, apply=true and any current session. Then check skydive_windows with app_id.")
    except (ValueError, KeyError, OSError):
        return result


def remember(item, alias):
    if not _label(alias, 64) or not (q := _normal(alias)) or any(c in alias for c in ":;&|<>"):
        raise ValueError("Use a short local nickname without a path or command.")
    with _edit() as file:
        data, exact, row = _get(item)
        if exact.get(q, set()) - {item}:
            raise ValueError("This nickname already identifies a different application.")
        if q not in exact:
            if len(row["learned"]) >= 20:
                raise ValueError("This application already has 20 nicknames.")
            # Never mutate a cached lookup, even if a disk write fails.
            data = _replace(data, item, row, learned=[*row["learned"], alias.strip()])
            _save(file, data)
        return dict(_summary(data), remembered=True)


def nicknames(item):
    """Only user-assigned names for one app, never its launch target or usage."""
    _, _, row = _get(item)
    return dict(id=item, name=row["name"], nicknames=list(row["learned"]))


def forget(item, alias):
    """Forget a specific user-assigned name, retaining the app and other names."""
    if not _label(alias, 64):
        raise ValueError("Select one saved nickname.")
    with _edit() as file:
        data, _, row = _get(item)
        remaining = [a for a in row["learned"] if a.casefold() != alias.strip().casefold()]
        if len(remaining) == len(row["learned"]):
            raise ValueError("No matching saved nickname for this application.")
        data = _replace(data, item, row, learned=remaining)
        _save(file, data)
        return dict(_summary(data), forgotten=True)


def _replace(data, item, row, **fields):
    return {**data, "items": {**data["items"], item: {**row, **fields}}}


def _launch(kind, target):
    env = {k: v for k, v in os.environ.items()
           if not re.search(r"TOKEN|PASSWORD|SECRET|API.?KEY|AUTHORIZATION|^FREEFALL_|^SKYUSE_", k, re.I)}
    cwd = str(Path.home())
    if kind == "windows_exe":
        cmd = [target]
        cwd = str(Path(target).parent)
    elif kind == "windows_aumid":
        cmd = [str(Path(os.environ["SystemRoot"]) / "explorer.exe"), "shell:AppsFolder\\" + target]
    elif kind == "mac_bundle":
        cmd = ["/usr/bin/open", "-a", target]
    elif kind == "linux_desktop":
        cmd = ["/usr/bin/gio", "launch", target]
        env["PATH"] = "/usr/local/bin:/usr/bin"
    else:
        raise ValueError("No launch target.")
    subprocess.Popen(cmd, cwd=cwd, shell=False, env=env, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def open_app(item, apply=False, wait_window_ms=None):
    if wait_window_ms is None:
        return _open_app(item, apply)
    if apply is not True or type(wait_window_ms) is not int or not 1 <= wait_window_ms <= 5000:
        raise ValueError("Use --wait-window-ms 1 to 5000 with --apply on an explicit launch.")
    from skyuse_windows import after_launch
    from skytools import invoke
    return after_launch(_open_app(item, True), item, wait_window_ms, invoke)


def session_launch(request, task, check):
    """Run inside the live session's serialized dispatch, under its own input lease."""
    if task is None or request.get("apply") is not True:
        raise ValueError("An active task and an explicit launch are required.")

    def authorize():
        task.before_input(request)
        check()

    authorize()
    result = _open_app(request["id"], True, authorize)
    if result["launched"]:
        task.progress([dict(action="open_app", applied=True)])
        result["next"] = ("Check skydive_windows with app_id. If the matching window is clear, "
                          "use focus with its window ID in this session. Do not repeat the launch.")
    return result


def _open_app(item, apply, authorize=None):
    if type(apply) is not bool:
        raise ValueError("Use a boolean apply flag.")
    _, _, row = _get(item)
    result = dict(id=item, name=row["name"], launchable=_launchable(row), launched=False)
    if not row["target"] or not apply:
        return result
    with _edit() as file:
        data, _, row = _get(item)
        binding = {"exec_id": row["exec_id"]} if "exec_id" in row else {}
        if not _launchable(row) or not app_inventory.valid_target(row["kind"], row["target"], row["name"], **binding):
            raise ValueError("Registration changed. Refresh the index before launching.")
        # A session already holds the user's lease. Recheck stop/goal after the
        # OS lookup. A token is only handled by the transport, never trusted here.
        if authorize:
            authorize()
        guard = None if authorize else ownership.reserve()
        try:
            _launch(row["kind"], row["target"])
        except (OSError, subprocess.SubprocessError):
            raise RuntimeError("The system could not start this application.") from None
        finally:
            if guard:
                guard.__exit__(None, None, None)
        # Count accepted launch requests, never infer success from a spawned process.
        try:
            _save(file, _replace(data, item, row, uses=min(row["uses"] + 1, 1_000_000)))
        except (OSError, ValueError):
            result["warning"] = "Could not save this preference. Check windows before retrying."
        return dict(result, launched=True, verified=False, next="Check skydive_windows before sending input.")


def clear(confirm=False):
    if confirm is not True:
        raise ValueError("Use clear --confirm to remove the local application index and learned nicknames.")
    with _edit() as file:
        file.unlink(missing_ok=True)
        _load.cache_clear()
        return {"enabled": False, "cleared": True, "apps": 0, "launchable": 0, "updated_at": None, "warnings": []}


def cli(args):
    p = argparse.ArgumentParser(prog="skyuse learn", description="Local application index. Run scan to opt in.")
    sub = p.add_subparsers(dest="action")
    sub.add_parser("status")
    sub.add_parser("scan", help="Refresh local registrations. No screen, documents, network or model.")
    find_p = sub.add_parser("find")
    find_p.add_argument("query")
    find_p.add_argument("--limit", default=5, type=int)
    page = sub.add_parser("browse", help="Show a local page of names without launch paths.")
    page.add_argument("--offset", default=0, type=int)
    page.add_argument("--limit", default=10, type=int)
    alias = sub.add_parser("remember")
    alias.add_argument("item")
    alias.add_argument("alias")
    sub.add_parser("nicknames").add_argument("item")
    remove = sub.add_parser("forget", help="Remove just one saved nickname.")
    remove.add_argument("item")
    remove.add_argument("alias")
    launch = sub.add_parser("open")
    launch.add_argument("item")
    launch.add_argument("--apply", action="store_true", help="Launch the selected application.")
    launch.add_argument("--wait-window-ms", type=int, help="Look for matching visible windows after launch (1 to 5000 ms).")
    sub.add_parser("clear").add_argument("--confirm", action="store_true")
    params = vars(p.parse_args(args))
    action = params.pop("action") or "status"
    fn = dict(status=status, scan=scan, find=find, browse=browse, remember=remember, nicknames=nicknames,
              forget=forget, open=open_app, clear=clear)[action]
    try:
        print(json.dumps(fn(**params), ensure_ascii=False))
        return 0
    except (OSError, KeyError, ValueError, RuntimeError) as exc:
        message = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else "Local application index unavailable."
        print(json.dumps({"error": message}), file=sys.stderr)
        return 1
