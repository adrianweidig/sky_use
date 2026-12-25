"""Sequential, user-originated follow-ups for the client that owns the brain (#142)."""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import sqlite3
from typing import TYPE_CHECKING

from ..tasks.queue import RequestQueue, follow_up, open_queue_store
from . import routines

if TYPE_CHECKING:
    from ..live import LiveAgent


log = logging.getLogger(__name__).warning


class QueuedSession:
    # Session supplies the lifecycle and target of this queue.
    if TYPE_CHECKING:
        stopping: bool
        live: LiveAgent | None
        mode: str
        target_app: str | None
        capture_mode: str
        user_tasks: set[int]

        def guard_tripped(self) -> bool: ...
        def turn_busy(self) -> bool: ...

    def init_queue(self, queue):
        self.queue = queue
        self.queue_store = None
        self.queue_updates = set()
        self.closing = False

    def open_private_queue(self, data):
        if "task.queue" not in self.capabilities:
            return
        if not self.owner or self.local or self.queue is not None:
            raise ValueError("queue unavailable")
        try:
            self.queue_store = open_queue_store(self.cfg.data_dir, data.get("queue_key"))
            self.queue = RequestQueue(self.queue_store)
        except (ValueError, OSError, sqlite3.Error) as exc:
            if self.queue_store is not None:
                self.queue_store.close()
                self.queue_store = None
            raise ValueError("queue unavailable") from exc

    async def maybe_enqueue(self, text):
        if (self.queue is None or self.closing or self.stopping
                or self.pending_clarification is not None
                or self.current not in self.user_tasks or not self.turn_busy()
                or not (request := follow_up(text))):
            return False
        try:
            self.queue_control(self.queue, "queue.add", {"text": request})
        except (ValueError, sqlite3.Error, OverflowError):
            await self.emit("error", code="queue", message="Could not queue the request. Check space and length.")
        await self.publish_queue()
        return True

    def queue_control(self, queue: RequestQueue, kind: str, data: dict) -> None:
        if kind == "queue.add" and data.keys() == {"text"}:
            if self.guard_tripped() or self.stopping or self.closing or self.live is not None:
                raise ValueError("queue unavailable")
            queue.append(data["text"], self.mode, self.target_app, self.capture_mode, self.queue_policy(data["text"]))
            # Queue while idle stages work for review. Only Resume starts it.
            if self.current not in self.user_tasks or not self.turn_busy():
                queue.paused = True
        elif kind == "queue.pause" and not data:
            queue.paused = True
        elif kind == "queue.resume" and not data:
            self.resume_queue()
        elif kind == "queue.cancel" and data.keys() == {"id"} and type(data["id"]) is int:
            queue.remove(data["id"])
        elif kind == "queue.reorder" and data.keys() == {"ids"}:
            ids = data["ids"]
            if not isinstance(ids, list) or len(ids) > 32 or any(type(key) is not int for key in ids):
                raise ValueError("invalid queue order")
            queue.reorder(ids)
        else:
            raise ValueError("invalid queue control")

    def queue_policy(self, text):
        # A reconnect must not silently switch providers or turn confirmations off.
        routine = routines.match(self.routines, text)
        vendors = set(self.cfg.base_urls)
        for spec in (self.cfg.provider, self.cfg.decider, *self.cfg.fallback):
            vendors.update(spec.split(":")[:-1])
        endpoints = {k: self.cfg.base_url_unchecked(k) for k in sorted(vendors)}
        policy = json.dumps([
            self.cfg.provider, self.cfg.decider, self.cfg.fallback, self.confirmations,
            self.act_min_confidence, self.platform, self.consent, self.display,
            endpoints, self.cfg.mcp_servers, self.cfg.risk_confirm_on_failure,
            self.cfg.browser_lane, self.display_all, list(self._screen_ids),
            routines.routine_digest(routine) if routine else None,
        ], sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(policy.encode()).hexdigest()

    def queue_compatible(self, request):
        return (request.mode, request.target, request.capture, request.policy) == (
            self.mode,
            self.target_app,
            self.capture_mode,
            self.queue_policy(request.text),
        )

    async def publish_queue(self):
        if self.queue is None:
            return
        items = [
            dict(id=r.id, text=r.text, mode=r.mode, compatible=self.queue_compatible(r)) for r in self.queue.pending()
        ]
        await self.emit("queue.updated", paused=self.queue.paused, items=items)

    def resume_queue(self):
        if self.queue is None:
            raise ValueError("queue unavailable")
        if (self.stopping or self.closing or self.guard_tripped() or self.live is not None
                or self.pending_clarification is not None or self.frames_held is not None
                or (self.turn_busy() and self.current not in self.user_tasks)):
            raise ValueError("cannot resume queue now")
        self.queue.paused = False
        if not self.turn_busy():
            self._advance()

    def _advance(self):
        queue = self.queue
        if queue is None or queue.paused or self.closing:
            return
        queue.paused = True  # fail closed on a guard, setup or storage error
        if (self.closing or self.frames_held is not None or self.pending_clarification is not None
                or self.pending or not self.can_start_frame_activity()):
            return
        if pending := queue.pending():
            request = pending[0]
            if not self.queue_compatible(request):
                return
            # Never reuse pointer coordinates from an earlier screen.
            self.request_pointer = None
            self.last_scroll = None
            self._start(request.text, user=True)
            try:
                queue.remove(request.id)
            except Exception:
                if self.job is not None:
                    self.job.cancel()
                if self.current is not None:
                    self.stopped.add(self.current)
                    self.tasks.done(self.current)
                    self.current = None
                raise
        queue.paused = False

    def _watch_request(self, task_id: int, task: asyncio.Task, queue: RequestQueue) -> None:
        # The job must have released the turn before start checks idle().
        # Stop pauses synchronously, even if this callback is already scheduled.
        def finished(job):
            if job is not self.job or queue is not self.queue or self.stopping or self.closing:
                return
            if (job.cancelled() or job.exception() is not None
                    or task_id in self.stopped or task_id in self.asked):
                queue.paused = True
            try:
                self._advance()
            except Exception:
                log("Queue paused: could not start the next request")
            update = asyncio.create_task(self._notify_queue())
            self.queue_updates.add(update)
            update.add_done_callback(self.queue_updates.discard)

        task.add_done_callback(finished)

    async def _notify_queue(self):
        try:
            await self.publish_queue()
        except Exception:
            if self.queue is not None:
                self.queue.paused = True
            log("Queue paused: could not publish the pending list")
