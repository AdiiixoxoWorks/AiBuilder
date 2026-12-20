"""Thread-safe event hub for WebSocket broadcasts and activity logs."""
from __future__ import annotations

import asyncio
import threading
from typing import Any

from .db import Database
from .util import now_iso, redact, redact_obj


class EventHub:
    """Fan-out queue. Engine/controller threads publish; the asyncio task sends to sockets."""

    def __init__(self, db: Database | None = None):
        self.db = db
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[dict[str, Any]] | None = None
        self._origin_thread: int | None = None
        self._pending: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._subscribers: list[Any] = []

    def bind_loop(self, loop: asyncio.AbstractEventLoop, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            self._loop = loop
            self._queue = queue
            self._origin_thread = threading.get_ident()
            pending, self._pending = self._pending, []
        for item in pending:
            loop.call_soon_threadsafe(queue.put_nowait, item)

    def publish(self, event_type: str, data: dict[str, Any]) -> None:
        """Publish a transient UI event. Never include credentials here."""
        event = {"type": event_type, "data": redact_obj(data), "ts": now_iso()}
        with self._lock:
            loop, queue = self._loop, self._queue
            if loop is None or queue is None:
                self._pending.append(event)
                if len(self._pending) > 500:
                    self._pending = self._pending[-500:]
                return
        try:
            loop.call_soon_threadsafe(queue.put_nowait, event)
        except RuntimeError:
            pass

    def log(
        self,
        message: str,
        *,
        level: str = "info",
        category: str = "system",
        project_id: str | None = None,
        job_id: str | None = None,
        data: dict[str, Any] | None = None,
        broadcast: bool = True,
    ) -> dict[str, Any]:
        """Persist an activity entry and broadcast it. Message/data are redacted."""
        entry = {
            "ts": now_iso(),
            "level": level,
            "category": category,
            "message": redact(message)[:2000],
            "project_id": project_id,
            "job_id": job_id,
            "data": redact_obj(data or {}),
        }
        if self.db is not None:
            self.db.add_log(entry)
        if broadcast:
            self.publish("activity", entry)
        return entry
