"""Task store (SQLite): active / queued / done tasks, notes and history."""

from __future__ import annotations

import builtins
import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..typed_text import scrub as scrub_typed
from ..private_fs import ensure_private_dir, make_owner_only

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('active','queued','done')),
  created REAL NOT NULL,
  updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER,
  text TEXT NOT NULL,
  created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER,
  session TEXT,
  kind TEXT NOT NULL,
  text TEXT NOT NULL,
  created REAL NOT NULL
);
"""


@dataclass
class Task:
    id: int
    title: str
    status: str


class TaskStore:
    """`next_id`: where new task ids come from. The brain's Hub passes one
    counter to every app session, so a task id is never reused while the
    brain runs: an MCP client still polling an id from before a reconnect
    gets "unknown task", never a newer task with the same number (public
    #1039). Without it, ids count from 1 in this store (SQLite AUTOINCREMENT)."""

    def __init__(self, path: str | Path = ":memory:", session: str = "", next_id: Callable[[], int] | None = None):
        in_memory = str(path) == ":memory:"
        if not in_memory:
            # Private like the brain's control socket, which shares this folder.
            ensure_private_dir(Path(path).parent)
            make_owner_only(path)
            for suffix in ("-wal", "-shm", "-journal"):
                make_owner_only(str(path) + suffix, create=False)
        self.db = sqlite3.connect(str(path))
        try:
            self.db.executescript(SCHEMA)
        except BaseException:
            self.db.close()
            raise
        self._scope = ""
        self.session = session
        self.next_id = next_id
        self.on_disk = not in_memory
        self._raw_notes: dict[int, str] = {}  # note id -> the note as written (on disk: stored scrubbed)
        if in_memory:
            # Sessions publish notes for every task. The rowid already orders each task's notes by id.
            self.db.execute("CREATE INDEX notes_by_task ON notes(task_id)")

    def close(self) -> None:
        self.db.close()

    def isolate_request(self) -> None:
        """One CLI invocation. Other sessions' task IDs never become implicit instructions."""
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS request_archive (
              id INTEGER PRIMARY KEY, title TEXT NOT NULL, reason TEXT NOT NULL,
              created REAL NOT NULL, updated REAL NOT NULL
            );
            CREATE TEMP TABLE run_ids (id INTEGER PRIMARY KEY);
            CREATE TEMP TRIGGER remember_request AFTER INSERT ON main.tasks
            BEGIN
              INSERT INTO run_ids(id) VALUES (NEW.id);
            END;
        """)
        # A constant SQL fragment, never populated with request content.
        self._scope = " AND id IN (SELECT id FROM temp.run_ids)"

    def archive_request(self, reason: str) -> None:
        """Leave finished jobs alone. Preserve the IDs and notes of unfinished jobs."""
        if not self._scope:
            raise RuntimeError("archive requires an isolated request")
        with self.db:
            self.db.execute(
                "INSERT INTO request_archive(id,title,reason,created,updated) "
                "SELECT id,title,?,created,? FROM tasks WHERE status!='done'" + self._scope,
                (reason, time.time()),
            )
            for (key,) in self.db.execute("SELECT id FROM tasks WHERE status!='done'" + self._scope):
                self._write_history("task_archived", reason, key)
            self.db.execute("DELETE FROM tasks WHERE status!='done'" + self._scope)

    def resume_request(self, task_id: int) -> Task | None:
        """Operator-only, before the planner sees a frame. Never invoked by a task line."""
        if not self._scope or not 1 <= task_id <= (1 << 63) - 1:
            return None
        with self.db:
            restored = self.db.execute(
                "INSERT INTO tasks(id,title,status,created,updated) "
                "SELECT id,title,'active',created,? FROM request_archive WHERE id=?",
                (time.time(), task_id),
            )
            if not restored.rowcount:
                return None
            self.db.execute("DELETE FROM request_archive WHERE id=?", (task_id,))
            self._write_history("task_resumed", "", task_id)
        return self.get(task_id)

    def _row(self, r) -> Task:
        return Task(r[0], r[1], r[2])

    def add(self, title: str, activate: bool = False) -> Task:
        now = time.time()
        # The id first: if asking for it fails, nothing has changed yet, and the
        # active task stays active (public #1178 review: a failed id used to
        # leave the active task queued in an open transaction the next write
        # committed).
        new_id = self.next_id() if self.next_id else None  # None: AUTOINCREMENT
        status = "queued"
        with self.db:  # one transaction: both changes, or neither
            if activate or self.active() is None:
                self._deactivate()
                status = "active"
            cur = self.db.execute(
                "INSERT INTO tasks (id, title, status, created, updated) VALUES (?,?,?,?,?)",
                (new_id, title, status, now, now),
            )
            # Titles are the user's requests, stored as asked: a task is re-run
            # from its title, so it is never scrubbed.
            task_id = cur.lastrowid
            if task_id is None:
                raise sqlite3.DatabaseError("Task insert returned no row ID")
            self._write_history("task_add", title, task_id)
        return Task(task_id, title, status)

    def _deactivate(self) -> None:
        self.db.execute("UPDATE tasks SET status='queued', updated=? WHERE status='active'" + self._scope, (time.time(),))

    def activate(self, task_id: int) -> Task | None:
        if self.get(task_id) is None:
            return None
        with self.db:
            self._deactivate()
            self.db.execute("UPDATE tasks SET status='active', updated=? WHERE id=?", (time.time(), task_id))
            self._write_history("task_activate", "", task_id)
        return self.get(task_id)

    def done(self, task_id: int) -> Task | None:
        if self.get(task_id) is None:
            return None
        with self.db:
            self.db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (time.time(), task_id))
            self._write_history("task_done", "", task_id)
        return self.get(task_id)

    def get(self, task_id: int) -> Task | None:
        r = self.db.execute("SELECT id, title, status FROM tasks WHERE id=?" + self._scope, (task_id,)).fetchone()
        return self._row(r) if r else None

    def active(self) -> Task | None:
        r = self.db.execute(
            "SELECT id, title, status FROM tasks WHERE status='active'" + self._scope + " ORDER BY updated DESC"
        ).fetchone()
        return self._row(r) if r else None

    def list(self, status: str | None = None) -> builtins.list[Task]:
        if status:
            rows = self.db.execute("SELECT id, title, status FROM tasks WHERE status=?" + self._scope + " ORDER BY id", (status,))
        else:
            rows = self.db.execute("SELECT id, title, status FROM tasks WHERE 1" + self._scope + " ORDER BY id")
        return [self._row(r) for r in rows]

    def recent(self, limit: int) -> builtins.list[Task]:
        """The last tasks, in the same order as list()."""
        rows = self.db.execute("SELECT id, title, status FROM tasks WHERE 1" + self._scope + " ORDER BY id DESC LIMIT ?", (limit,))
        return [self._row(r) for r in rows][::-1]

    def note_targets_since(self, note_id: int) -> builtins.list[tuple[int, int | None]]:
        """Notes are append-only. Return new note ids and their targets without loading the text."""
        return self.db.execute("SELECT id, task_id FROM notes WHERE id > ? ORDER BY id", (note_id,)).fetchall()

    def note(self, text: str, task_id: int | None = None) -> None:
        if task_id is None:
            a = self.active()
            task_id = a.id if a else None
        self.note_for(task_id, text)

    def note_for(self, task_id: int | None, text: str) -> None:
        """Save to the chosen task. An unassigned note stays unassigned.

        A store on disk (tasks.sqlite) writes the note with typed values as
        their length (typed_text.scrub) and keeps the note as written in
        memory, so this process's planner still reads it whole. A store in
        memory keeps it as written."""
        stored = scrub_typed(text) if self.on_disk else text
        cur = self.db.execute(
            "INSERT INTO notes (task_id, text, created) VALUES (?,?,?)", (task_id, stored, time.time())
        )
        if stored != text and cur.lastrowid is not None:
            self._raw_notes[cur.lastrowid] = text
        self.db.commit()

    def notes(self, task_id: int | None = None, limit: int = 10) -> builtins.list[str]:
        if self._scope and (task_id is None or self.get(task_id) is None):
            return []
        if task_id is None:
            rows = self.db.execute("SELECT id, text FROM notes ORDER BY id DESC LIMIT ?", (limit,))
        else:
            rows = self.db.execute(
                "SELECT id, text FROM notes WHERE task_id=? ORDER BY id DESC LIMIT ?", (task_id, limit)
            )
        return [self._raw_notes.get(r[0], r[1]) for r in rows][::-1]

    def log(self, kind: str, text: str, task_id: int | None = None) -> None:
        with self.db:
            self._write_history(kind, text, task_id)

    def _write_history(self, kind: str, text: str, task_id: int | None) -> None:
        self.db.execute(
            "INSERT INTO history (task_id, session, kind, text, created) VALUES (?,?,?,?,?)",
            (task_id, self.session, kind, text, time.time()),
        )

    def summary(self) -> str:
        rows = self.db.execute("SELECT id, title, status FROM tasks WHERE status!='done'" + self._scope + " ORDER BY id")
        return "\n".join(f"#{task_id} [{status}] {title}" for task_id, title, status in rows) or "none"
