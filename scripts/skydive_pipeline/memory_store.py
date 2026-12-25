"""Opt-in local memory. SQLite is authoritative. Hindsight is an optional loopback mirror."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import threading
import unicodedata

from . import memory_hindsight as remote

TOPICS = ("general", "browser", "desktop", "editor", "learning", "live", "models", "studio", "tutorial", "voice")
MAX_RECORDS = 8192
MAX_BYTES = 64 * 1024 * 1024
AMBIGUOUS = "Use a short, plain note without paths, URLs, contact details, credentials or long IDs."
INVALID = "SkyUse needs a private, valid memory database in its user directory."
NOT_ENABLED = "Enable SkyUse memory first."
_PRIVATE = re.compile(
    r"(?i)(?:[/\\]{2}|[a-z]:[/\\]|[/\\](?:users|home|root|tmp|var|etc|appdata)[/\\]|"
    r"\S+@\S+|https?:|www\.|(?:\b(?:password|passwort|passphrase|bearer|authorization|secret|"
    r"api[-_ ]?key|private[-_ ]?key|kennwort|access[-_ ]?token|cookie|refresh[-_ ]?token)\b)|"
    r"(?:^|[^a-z0-9])(?:sk-|gh[pousr]_|github_pat_|hf_|xox[baprs]-|AKIA)[a-z0-9_-]{6,}|"
    r"\b[a-z0-9_+-]{24,}\b|(?:\d[ ().-]?){8,}|(?:\d{1,3}\.){3}\d{1,3})"
)


def path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library/Application Support"
    else:
        base = Path(os.getenv("XDG_STATE_HOME") or Path.home() / ".local/state")
    folder = base / "SkyUse/memory"
    if (not base.is_absolute() or any(_link(p) for p in (folder.parent, folder))
            or not folder.resolve().is_relative_to(base.resolve())):
        raise ValueError(INVALID)
    return folder / "skyuse.sqlite3"


def _link(p):
    return p.is_symlink() or getattr(p, "is_junction", lambda: False)()


def _check(info, *, directory=False):
    if (not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            or (not directory and (info.st_nlink != 1 or info.st_size > MAX_BYTES))
            or (os.name == "posix" and (info.st_uid != os.getuid() or info.st_mode & 0o077))):
        raise ValueError(INVALID)


def _prepare(file, create=False):
    if _link(file.parent):
        raise ValueError(INVALID)
    if create:
        file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not file.parent.exists():
        return False
    _check(file.parent.stat(), directory=True)
    for part in ("", "-journal", "-wal", "-shm"):
        child = file.with_name(file.name + part)
        if _link(child):
            raise ValueError(INVALID)
        if child.exists():
            _check(child.stat())
    if not create:
        return file.exists()
    fd = os.open(file, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        _check(os.fstat(fd))
    finally:
        os.close(fd)
    return True


@contextmanager
def _db(*, create=False, edit=False):
    file = path()
    if not _prepare(file, create):
        yield None
        return
    con = sqlite3.connect(file.as_uri() + ("?mode=rw" if create or edit else "?mode=ro"),
                          uri=True, timeout=.5, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA trusted_schema = OFF")
        con.execute("PRAGMA temp_store = MEMORY")
        if create or edit:
            con.execute("PRAGMA secure_delete = ON")
            con.execute("BEGIN IMMEDIATE")
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if create and version == 0:
            con.execute("CREATE TABLE state (id INTEGER PRIMARY KEY CHECK (id=1), "
                        "enabled INTEGER NOT NULL, origin TEXT NOT NULL, space TEXT NOT NULL)")
            con.execute("INSERT INTO state VALUES (1, 0, '', ?)", (secrets.token_hex(16),))
            con.execute("CREATE TABLE notes (id TEXT PRIMARY KEY, topic TEXT NOT NULL, "
                        "kind TEXT NOT NULL, body TEXT NOT NULL, created TEXT NOT NULL, "
                        "updated TEXT NOT NULL, uses INTEGER NOT NULL, rev INTEGER NOT NULL, "
                        "sent INTEGER NOT NULL, UNIQUE (topic,kind,body))")
            con.execute("CREATE INDEX recent ON notes(updated DESC)")
            con.execute("CREATE TABLE removed (id TEXT PRIMARY KEY)")
            con.execute("PRAGMA user_version = 1")
        elif version != 1:
            raise ValueError(INVALID)
        yield con
        con.commit()
    finally:
        con.close()


def _state(db):
    if db is None:
        return dict(enabled=0, origin="", space="")
    row = db.execute("SELECT * FROM state WHERE id=1").fetchone()
    if not row:
        raise ValueError(INVALID)
    if row["origin"]:
        remote.validate_url(row["origin"])
    return dict(row)


def status():
    with _db() as db:
        state = _state(db)
        count = pending = removals = 0
        if db is not None:
            count, pending = db.execute("SELECT count(*), coalesce(sum(rev>sent),0) FROM notes").fetchone()
            removals = db.execute("SELECT count(*) FROM removed").fetchone()[0]
        return dict(enabled=bool(state["enabled"]), notes=count, hindsight=bool(state["origin"]),
                    queued=pending if state["origin"] else 0, deletions=removals, storage="SQLite")


def enable(*, origin=None):
    if origin is not None:
        origin = remote.validate_url(origin)
    with _db(create=True) as db:
        state = _state(db)
        if origin and state["origin"] and origin != state["origin"]:
            raise ValueError("Disconnect the previous Hindsight bank before changing its URL.")
        db.execute("UPDATE state SET enabled=1, origin=?", (origin or state["origin"],))
    return status()


def disable():
    with _db(edit=True) as db:
        if db is not None:
            db.execute("UPDATE state SET enabled=0")
    return status()


def _enabled(db):
    state = _state(db)
    if not state["enabled"]:
        raise ValueError(NOT_ENABLED)
    return state


def _text(value, *, limit=360, optional=False):
    if not isinstance(value, str) or len(value) > limit or not value.isprintable():
        raise ValueError(AMBIGUOUS)
    value = " ".join(unicodedata.normalize("NFKC", value).split())
    if (not optional and not value) or len(value) > limit or _PRIVATE.search(value):
        raise ValueError(AMBIGUOUS)
    return value


def _topic(topic):
    if topic not in TOPICS:
        raise ValueError("Choose a supported memory topic.")
    return topic


def _public(row):
    return {k: row[k] for k in ("id", "kind", "topic", "body", "created", "updated", "uses")}


def _save(body, topic, kind):
    _topic(topic)
    body = _text(body)
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with _db(edit=True) as db:
        state = _enabled(db)
        data = (topic, kind, body)
        query = "SELECT * FROM notes WHERE topic=? AND kind=? AND body=?"
        row = db.execute(query, data).fetchone()
        if row is not None:
            db.execute("UPDATE notes SET updated=?, uses=uses+1, rev=rev+1 WHERE id=?", (now, row["id"]))
        else:
            if db.execute("SELECT count(*) FROM notes").fetchone()[0] >= MAX_RECORDS:
                raise ValueError("Memory is full. Remove unwanted notes before saving more.")
            db.execute("INSERT INTO notes VALUES (?,?,?,?,?,?,1,1,0)", (secrets.token_hex(16), *data, now, now))
        item = _public(db.execute(query, data).fetchone())
    return item, bool(state["origin"])


def add(body, topic="general"):
    item, _ = _save(body, topic, "note")
    return item


_METHODS = {"controls": "accessibility", "uia": "accessibility", "ocr": "OCR",
            "label": "label", "visual": "visual"}


def _observation(topic, method):
    return f"SkyUse verified a {topic} target using {method}."


def verification_history(topic):
    """Closed vocabulary only. A hint is never evidence about the current frame."""
    _topic(topic)
    labels = {_observation(topic, method): method for method in set(_METHODS.values())}
    seen = []
    with _db() as db:
        _enabled(db)
        rows = db.execute("SELECT body,updated,uses FROM notes WHERE topic=? AND kind='verified' "
                          "ORDER BY updated DESC", (topic,))
        for body, updated, uses in rows:
            method = labels.pop(body, None)
            if not method or type(uses) is not int or uses < 1:
                continue
            try:
                stamp = datetime.fromisoformat(updated)
                if stamp.tzinfo is None:
                    continue
                stamp = stamp.astimezone(timezone.utc).isoformat(timespec="seconds")
            except (TypeError, ValueError, OverflowError):
                continue
            seen.append({"method": method, "count": uses, "last_verified": stamp})
    if not seen:
        return None
    return {"topic": topic, "previous_verifications": sum(row["count"] for row in seen),
            "methods": seen, "advisory_only": True}


def verified(topic: str, source: str):
    """Only store a closed vocabulary of observations. Never inspect a goal or a screenshot here."""
    method = _METHODS.get(source, "label") if isinstance(source, str) else "label"
    _, connected = _save(_observation(topic, method), topic, "verified")
    if connected:
        background_sync()


def find(query="", *, topic=None, limit=8, semantic=False, observations_only=False):
    query = _text(query, limit=160, optional=True)
    if topic is not None:
        _topic(topic)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Choose a result limit from 1 to 100.")
    with _db() as db:
        state = _enabled(db)
    matched = []
    semantic_state = "off"
    if semantic and state["origin"] and query:
        try:
            matched = remote.Bank(state["origin"], state["space"]).recall(query)
            semantic_state = "ready"
        except remote.Unavailable:
            semantic_state = "offline"
    words = set(re.findall(r"\w+", query.casefold()))
    with _db() as db:
        if state != _enabled(db):
            raise ValueError("The memory configuration changed.")
        where = " WHERE topic=?" if topic else ""
        rows = db.execute("SELECT * FROM notes" + where + " ORDER BY updated DESC", (topic,) if topic else ())
        ranked = []
        order = {key: len(matched)-i for i, key in enumerate(matched)}
        for row in rows:
            if observations_only and row["kind"] != "verified":
                continue
            body = (row["topic"] + " " + row["body"]).casefold()
            lexical = sum(word in body for word in words)
            semantic_rank = order.get(row["id"], 0)
            if not words or lexical or semantic_rank:
                ranked.append((lexical, semantic_rank, row["updated"], row))
        ranked.sort(key=lambda i: i[:3], reverse=True)
        return {"notes": [_public(it[3]) for it in ranked[:limit]], "semantic": semantic_state,
                "advisory_only": True, "matched_documents": sum(it[1]>0 for it in ranked[:limit])}


def forget(key):
    if not isinstance(key, str) or not remote.DOCUMENT.fullmatch(key):
        raise ValueError("Provide the complete ID of one memory.")
    with _db(edit=True) as db:
        state = _state(db)
        if db is None or db.execute("DELETE FROM notes WHERE id=?", (key,)).rowcount != 1:
            raise ValueError("Memory not found.")
        if state["origin"]:
            db.execute("INSERT OR IGNORE INTO removed VALUES (?)", (key,))
    return status()


def clear():
    with _db(edit=True) as db:
        if db is not None:
            if _state(db)["origin"]:
                db.execute("INSERT OR IGNORE INTO removed SELECT id FROM notes")
            db.execute("DELETE FROM notes")
    return status()


@contextmanager
def _mirror_lock():
    """Only one sync may modify this device's documents, even across agent processes."""
    file = path().with_name("mirror.lock")
    if _link(file):
        raise ValueError(INVALID)
    fd = os.open(file, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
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
            raise RuntimeError("Hindsight sync is already running.") from None
        yield
    finally:
        os.close(fd)


def sync(*, limit=64, disconnect=False):
    """Retry pending changes. A failed transfer never rolls back local edits."""
    if type(limit) is not int or not 1 <= limit <= MAX_RECORDS:
        raise ValueError("Invalid sync limit.")
    with _db() as db:
        state = _state(db)
    if not state["origin"]:
        raise ValueError("Choose a local Hindsight connection first.")
    if not state["enabled"] and not disconnect:
        raise ValueError(NOT_ENABLED)
    bank = remote.Bank(state["origin"], state["space"])
    submitted = deleted = 0

    def current(db):
        if _state(db) != state:
            raise RuntimeError("Memory settings changed. Sync stopped.")

    with _mirror_lock():
        with _db() as db:
            current(db)
            if disconnect:
                drops = [row[0] for row in db.execute("SELECT id FROM removed UNION SELECT id FROM notes")]
                rows = []
            else:
                drops = [row[0] for row in db.execute("SELECT id FROM removed LIMIT ?", (limit,))]
                rows = [dict(row) for row in db.execute(
                    "SELECT * FROM notes WHERE rev>sent ORDER BY updated LIMIT ?", (limit-len(drops),))]
        if not disconnect:
            bank.ensure()
        for key in drops:
            with _db() as db:
                current(db)
            bank.forget(key)
            with _db(edit=True) as db:
                current(db)
                if disconnect:
                    db.execute("UPDATE notes SET sent=0 WHERE id=?", (key,))
                db.execute("DELETE FROM removed WHERE id=?", (key,))
            deleted += 1
        for offset in range(0, len(rows), 16):
            with _db() as db:
                current(db)
                batch = [row for row in rows[offset:offset+16] if db.execute(
                    "SELECT 1 FROM notes WHERE id=? AND rev=?", (row["id"], row["rev"])).fetchone()]
            bank.retain(batch)
            with _db(edit=True) as db:
                current(db)
                for row in batch:
                    db.execute("UPDATE notes SET sent=? WHERE id=? AND rev=?",
                               (row["rev"], row["id"], row["rev"]))
                    submitted += 1
        if disconnect:
            with _db(edit=True) as db:
                current(db)
                if db.execute("SELECT 1 FROM removed LIMIT 1").fetchone():
                    raise RuntimeError("Memory was edited during sync. Retry disconnect.")
                db.execute("UPDATE state SET origin='', space=?", (secrets.token_hex(16),))
                db.execute("UPDATE notes SET sent=0")
    return dict(status(), submitted=submitted, deleted=deleted)


_ERRORS = (ValueError, KeyError, OSError, RuntimeError, sqlite3.Error)
_syncing = threading.Lock()


def background_sync():
    # Keep memory off the input and capture paths. A short-lived client may exit
    # at any time. Unacknowledged writes will be retried on the next sync.
    if not _syncing.acquire(blocking=False):
        return

    def worker():
        try:
            sync(limit=16)
        except _ERRORS:
            pass
        finally:
            _syncing.release()
    try:
        threading.Thread(target=worker, name="SkyUse memory", daemon=True).start()
    except RuntimeError:
        _syncing.release()


def cli(args):
    p = argparse.ArgumentParser(prog="skyuse memory", description="Private local notes and verified task counts.")
    sub = p.add_subparsers(dest="action", required=True)
    for act in ("status", "disable"):
        sub.add_parser(act)
    en = sub.add_parser("enable", help="Enable SQLite on this device. Optional Hindsight sync is loopback-only.")
    g = en.add_mutually_exclusive_group()
    g.add_argument("--hindsight", metavar="URL", help="Local Hindsight origin, e.g. http://127.0.0.1:8888")
    g.add_argument("--hindsight-hermes", action="store_true", help="Use the local Hermes API origin with a separate SkyUse bank.")
    note = sub.add_parser("add", help="Provide one public-safe note on standard input.")
    note.add_argument("--topic", choices=TOPICS, default="general")
    lookup = sub.add_parser("find")
    lookup.add_argument("query", nargs="?", default="")
    lookup.add_argument("--topic", choices=TOPICS)
    lookup.add_argument("--limit", type=int, default=8)
    lookup.add_argument("--semantic", action="store_true", help="Also rank known local note IDs via Hindsight.")
    sub.add_parser("forget").add_argument("id")
    for act in ("clear", "disconnect"):
        sub.add_parser(act).add_argument("--confirm", action="store_true", required=True)
    sub.add_parser("sync").add_argument("--limit", type=int, default=64)
    opts = p.parse_args(args)
    action = opts.action
    try:
        if action == "enable":
            origin = remote.hermes_url() if opts.hindsight_hermes else opts.hindsight
            data = enable(origin=origin)
        elif action == "find":
            data = find(opts.query, topic=opts.topic, limit=opts.limit, semantic=opts.semantic)
        elif action == "add":
            item = add(sys.stdin.readline(363).rstrip("\r\n"), opts.topic)
            data = dict(status(), id=item["id"])
        elif action == "forget":
            data = forget(opts.id)
        elif action == "sync":
            data = sync(limit=opts.limit)
        elif action == "disconnect":
            data = sync(disconnect=True)
        else:
            data = {"status": status, "disable": disable, "clear": clear}[action]()
        print(json.dumps(data, ensure_ascii=True))
        return 0
    except (OSError, sqlite3.Error, KeyError):
        print(INVALID, file=sys.stderr)
    except (ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
    return 1
