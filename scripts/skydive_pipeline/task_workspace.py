"""Volatile task notes and owner-supplied history. No filesystem or remote account."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import re
import threading
import unicodedata

from .annotations import identifier, require, text
from .local_events import Receipts, assemble, attachment_kind, parts

TASKS = frozenset(("activate", "dismiss", "finish"))
_STATES = frozenset(("active", "queued", "paused", "finished", "dismissed"))
_ROLES = frozenset(("user", "assistant", "harness"))
_FILE = re.compile(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,62}")
_NOTE_BYTES = 16_384
_TOTAL_BYTES = 524_288
_WORDS = 32_768


def _body(value, size=_NOTE_BYTES):
    require(type(value) is str and len(value) <= size and
            all(ch in "\n\t" or (ch.isprintable() and unicodedata.category(ch) != "Cf")
                for ch in value) and len(value.encode("utf-8")) <= size, "invalid_note")
    return value


def _path(name):
    require(type(name) is str and 0 < len(name) <= 144, "invalid_note_path")
    parts = name.split("/")
    require(len(parts) <= 4 and all(_FILE.fullmatch(p) and not p.endswith(".") for p in parts),
            "invalid_note_path")
    return name


def _range(value, lo, hi):
    require(type(value) is int and lo <= value <= hi, "invalid_query")
    return value


@dataclass(frozen=True)
class Entry:
    sequence: int
    task: str | None = field(repr=False)
    role: str
    kind: str
    body: str = field(repr=False)


@dataclass
class Work:
    title: str = field(repr=False)
    state: str = "queued"
    changed: int = 0


@dataclass(frozen=True)
class Checkpoint:
    """Explicit local handoff of tasks and notes. No journal, actions or authority."""
    revision: int
    tasks: tuple = field(repr=False)
    notes: tuple = field(repr=False)


class TaskQueue:
    """Owner-specific working set. None denotes a separate shared notes shelf.

    Note revisions cover the entire workspace so a stale edit cannot apply to
    a different version of a task. Queries return values, never live objects.
    History contains only explicitly supplied text and small control receipts.
    """

    def __init__(self, *, events=None):
        self._owner = threading.get_ident()
        self._closed = False
        self._items = {}
        self._notes = {}
        self._history = deque(maxlen=256)
        self._attachments = {}
        self.events = Receipts() if events is None else events
        self._number = self.revision = 0
        self.active = None

    @property
    def closed(self):
        return self._closed

    def _check(self):
        require(not self._closed and threading.get_ident() == self._owner, "workspace_unavailable")

    def _task(self, key, *, optional=False, mutable=False):
        self._check()
        if optional and key is None:
            return None
        require(identifier(key) in self._items, "unknown_task")
        item = self._items[key]
        if mutable:
            require(item.state not in ("finished", "dismissed"), "inactive_task")
        return item

    def _change(self, *items):
        self.revision += 1
        for item in items:
            if item is not None:
                item.changed = self.revision

    def add(self, task_id, title):
        self._check()
        identifier(task_id)
        require(task_id not in self._items and len(self._items) < 128, "invalid_task")
        item = Work(text(title, 160))
        self._items[task_id] = item
        self._change(item)
        self.events.add("label")

    def title(self, key, value=None):
        item = self._task(key, mutable=value is not None)
        if value is not None:
            item.title = text(value, 160)
            self._change(item)
            self.events.add("label")
        return item.title

    def apply(self, command):
        self._check()
        require(type(command) is dict and command.keys() == {"type", "taskID"}
                and type(command["type"]) is str and command["type"] in TASKS)
        key, action = command["taskID"], command["type"]
        item = self._task(key, mutable=True)
        old = None
        if action == "activate":
            if self.active is not None:
                old = self._items[self.active]
                old.state = "queued"
            self.active, item.state = key, "active"
        else:
            if action == "finish":
                require(key == self.active, "task_not_active")
            if self.active == key:
                self.active = None
            item.state = "finished" if action == "finish" else "dismissed"
        self._change(item, old)
        return dict(taskID=key, state=item.state)

    def pause(self, key):
        item = self._task(key, mutable=True)
        require(key == self.active, "task_not_active")
        self.active, item.state = None, "paused"
        self._change(item)

    def require_active(self):
        """A bridge without a task list is standalone. A managed one needs an active task."""
        self._check()
        if self._items:
            require(self.active in self._items and self._items[self.active].state=="active",
                    "task_not_active")

    def checkpoint(self):
        self._check()
        return Checkpoint(self.revision,
                          tuple((key,item.title,item.state) for key,item in self._items.items()),
                          tuple((key,path,value) for (key,path),value in self._notes.items()))

    def restore(self, snapshot, *, revision):
        """Restore into an empty workspace. The caller must activate a task again."""
        self._check()
        require(type(revision) is int and revision==self.revision, "stale_revision")
        require(not self._items and not self._notes and not self._history and not self._attachments,
                "workspace_not_empty")
        require(type(snapshot) is Checkpoint and type(snapshot.revision) is int
                and 0<=snapshot.revision<2**63 and type(snapshot.tasks) is tuple
                and len(snapshot.tasks)<=128 and type(snapshot.notes) is tuple
                and len(snapshot.notes)<=256,"invalid_checkpoint")
        # Validate in isolation. Keep even a partly corrupt snapshot from
        # producing any task, note or event in the receiving workspace.
        staged=TaskQueue()
        states={}
        for row in snapshot.tasks:
            require(type(row) is tuple and len(row)==3,"invalid_checkpoint")
            key,title,state=row
            require(type(state) is str and state in _STATES,"invalid_checkpoint")
            staged.add(key,title)
            states[key]=state
        require(sum(state=="active" for state in states.values())<=1,"invalid_checkpoint")
        batches={}
        seen=set()
        for row in snapshot.notes:
            require(type(row) is tuple and len(row)==3,"invalid_checkpoint")
            key,name,value=row
            staged._task(key,optional=True)
            address=key,_path(name)
            require(address not in seen,"duplicate_note")
            seen.add(address)
            batches.setdefault(key,[]).append(("write",name,value))
        for key,changes in batches.items():
            staged.patch(key,changes,revision=staged.revision)
        generation=max(snapshot.revision,self.revision)+1
        for key,item in staged._items.items():
            item.state="paused" if states[key]=="active" else states[key]
            item.changed=generation
        self._items,self._notes=staged._items,staged._notes
        self.active=None
        self.revision=generation
        self.events.add("memoryUpdate")
        return generation

    def queue(self, key):
        item = self._task(key, mutable=True)
        if self.active == key:
            self.active = None
        item.state = "queued"
        self._change(item)

    def list(self, *, state=None, query="", offset=0, limit=128, changed_after=0):
        self._check()
        require(state is None or type(state) is str and state in _STATES)
        _range(offset, 0, 128)
        _range(limit, 1, 128)
        _range(changed_after, 0, self.revision)
        needle = _body(query, 160).casefold()
        return tuple(dict(taskID=k, state=item.state) for k, item in self._items.items()
                     if (state is None or item.state == state) and item.changed > changed_after
                     and needle in item.title.casefold())[offset:offset+limit]

    def patch(self, key, changes, *, revision):
        """Apply a complete local transaction of (write|append|delete, path, text) edits."""
        item = self._task(key, optional=True, mutable=True)
        require(type(revision) is int and revision == self.revision, "stale_revision")
        require(type(changes) in (list, tuple) and 1 <= len(changes) <= 32, "invalid_patch")
        draft = self._notes.copy()
        for change in changes:
            require(type(change) in (tuple, list) and len(change) == 3, "invalid_patch")
            op, path, value = change
            require(type(op) is str and op in ("write", "append", "touch", "delete"), "invalid_patch")
            address = key, _path(path)
            if op == "delete":
                require(value is None and address in draft, "unknown_note")
                del draft[address]
            elif op == "touch":
                require(value is None, "invalid_patch")
                draft.setdefault(address, "")
            else:
                value = _body(value)
                if op == "append":
                    require(address in draft, "unknown_note")
                    value = _body(draft[address] + value)
                require(len(value.split()) <= 2048, "note_word_limit")
                draft[address] = value
        require(sum(k == key for k, _ in draft) <= 32 and len(draft) <= 256, "note_limit")
        require(sum(len(v.encode("utf-8")) for v in draft.values()) <= _TOTAL_BYTES and
                sum(len(v.split()) for v in draft.values()) <= _WORDS, "workspace_full")
        self._notes = draft
        self._change(item)
        self.events.add("memoryUpdate")
        return self.revision

    def write(self, key, name, value, *, revision, append=False):
        require(type(append) is bool)
        return self.patch(key, [("append" if append else "write", name, value)], revision=revision)

    def write_parts(self, key, name, transfer, chunks, *, expected_bytes, revision):
        self._task(key, optional=True, mutable=True)
        data = assemble(transfer,chunks,expected_bytes=expected_bytes,limit=_NOTE_BYTES)
        value = data.decode("utf-8","strict")
        for _ in chunks:
            self.events.add("memoryUpdateChunk")
        return self.write(key,name,value,revision=revision)

    def files(self, key):
        self._task(key, optional=True)
        return tuple(sorted(p for k,p in self._notes if k == key))

    def read(self, key, name, *, offset=0, limit=None):
        self._task(key, optional=True)
        slot = key, _path(name)
        require(slot in self._notes, "unknown_note")
        value = self._notes[slot]
        if limit is None and type(offset) is int and offset == 0:
            return value
        _range(offset, 0, _NOTE_BYTES)
        _range(limit, 1, 512)
        return "".join(value.splitlines(keepends=True)[offset:offset+limit])

    def search(self, key, query, *, limit=20, characters=160):
        self._task(key, optional=True)
        needle = text(query, 128).casefold()
        _range(limit, 1, 128)
        _range(characters, 1, 512)
        hits = []
        for name in self.files(key):
            for number, line in enumerate(self._notes[key,name].splitlines(), 1):
                if needle in line.casefold():
                    hits.append((name, number, line[:characters]))
                    if len(hits) == limit:
                        return tuple(hits)
        return tuple(hits)

    def remaining(self):
        self._check()
        return dict(bytes=_TOTAL_BYTES-sum(len(v.encode("utf-8")) for v in self._notes.values()),
                    words=_WORDS-sum(len(v.split()) for v in self._notes.values()),
                    notes=256-len(self._notes), tasks=128-len(self._items))

    def remember(self, key, role, body, *, kind="text"):
        require(type(kind) is str and kind in ("text","receipt","observation"), "invalid_entry")
        return self._remember(key,role,body,kind)

    def _remember(self, key, role, body, kind):
        self._task(key, optional=True)
        require(type(role) is str and role in _ROLES,"invalid_entry")
        value = _body(body, 4096)
        if len(self._history)==self._history.maxlen:
            self._attachments.pop(self._history[0].sequence,None)
        self._number += 1
        self._history.append(Entry(self._number, key, role, kind, value))
        return self._number

    def attach(self, key, role, data, *, caption=""):
        """Only bytes explicitly selected by the owner enter this history."""
        self._task(key,optional=True)
        kind=attachment_kind(data)
        require(len(self._attachments)<16 and len(data)+sum(map(len,self._attachments.values()))
                <=4_000_000,"attachment_capacity")
        seq=self._remember(key,role,caption,kind)
        self._attachments[seq]=data
        return seq

    def attachment(self, key, sequence, transfer, *, size=32768):
        self._task(key,optional=True)
        self.events.add("attachmentRequest")
        if (type(sequence) is not int or sequence not in self._attachments
                or not any(e.sequence==sequence and e.task==key for e in self._history)):
            self.events.add("attachmentUnavailable")
            raise ValueError("attachment_unavailable")
        chunks=parts(transfer,self._attachments[sequence],size=size)
        for _ in chunks:
            self.events.add("attachmentChunk")
        return chunks

    def history(self, key, *, role=None, kind=None, query="", after=0, before=None,
                limit=32, ascending=False):
        self._task(key, optional=True)
        require(type(ascending) is bool and (role is None or type(role) is str and role in _ROLES))
        require(kind is None or type(kind) is str and kind in ("text","receipt","observation","image","audio"))
        _range(limit, 1, 128)
        _range(after, 0, self._number)
        end = self._number+1 if before is None else _range(before, 1, self._number+1)
        needle = _body(query, 160).casefold()
        self.events.add("historyRequest")
        seq = self._history if ascending else reversed(self._history)
        return tuple(e for e in seq if e.task == key and after < e.sequence < end
                     and (role is None or role == e.role) and (kind is None or kind == e.kind)
                     and needle in e.body.casefold())[:limit]

    def clear_history(self, key):
        self._task(key, optional=True)
        for entry in self._history:
            if entry.task==key:
                self._attachments.pop(entry.sequence,None)
        self._history = deque((e for e in self._history if e.task != key), maxlen=256)

    def clear(self):
        self._check()
        self.active = None
        self._items.clear()
        self._notes.clear()
        self._history.clear()
        self._attachments.clear()
        self._change()

    def close(self):
        if not self._closed:
            self.clear()
            self._closed = True
            self.events.add("closed")
