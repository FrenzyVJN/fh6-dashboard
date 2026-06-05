"""Fan-out: latest-packet state + per-client queues with drop-on-overflow.

The publish path is sync (called from the UDP listener) and the subscribe
path is async (each WebSocket handler awaits its own queue). We use a plain
dict + a `threading.Lock` for the subscriber registry so the UDP thread can
publish without an event-loop hop, and `asyncio.Queue` per subscriber so the
WebSocket consumer can await naturally.
"""
from __future__ import annotations

import asyncio
import threading
import time
from typing import Any


class Fanout:
    """Holds the latest parsed snapshot and a set of WebSocket subscribers."""

    def __init__(self, queue_maxsize: int = 2) -> None:
        self._latest: dict | None = None
        self._latest_lock = threading.Lock()

        # Subscriber registry. WebSocket objects are the keys; values are
        # the asyncio.Queues they consume from. We touch this from both
        # the event loop (subscribe/unsubscribe in the WS handler) and
        # potentially the UDP thread (publish), so we guard with a lock.
        self._subscribers: dict[Any, asyncio.Queue] = {}
        self._subs_lock = threading.Lock()

        self._queue_maxsize = queue_maxsize
        self.packets_published: int = 0
        self.last_publish_ts_ms: int | None = None

    # --- publish side (called from any thread) ---------------------------

    def publish(self, snapshot: dict) -> None:
        """Update the latest snapshot and push to every subscriber.

        Drop-on-overflow: if a subscriber's queue is full, drop the oldest
        item before enqueueing the new one. This ensures slow clients
        always see the *latest* value, never a stale backlog.
        """
        self.packets_published += 1
        ts_ms = int(time.time() * 1000)
        self.last_publish_ts_ms = ts_ms
        with self._latest_lock:
            self._latest = snapshot

        with self._subs_lock:
            subs = list(self._subscribers.items())

        for ws, q in subs:
            try:
                if q.full():
                    # Drop oldest. We don't care about the value.
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                q.put_nowait(snapshot)
            except RuntimeError:
                # Loop may be closing; ignore. The handler will unsubscribe
                # when it sees the WebSocket close.
                pass

    # --- subscribe side (called from the event loop) ---------------------

    def latest(self) -> dict | None:
        with self._latest_lock:
            return self._latest

    def subscribe(self, ws: Any) -> asyncio.Queue:
        """Register a WebSocket as a subscriber. Returns its queue."""
        q: asyncio.Queue = asyncio.Queue(maxsize=self._queue_maxsize)
        with self._subs_lock:
            self._subscribers[ws] = q
        return q

    def unsubscribe(self, ws: Any) -> None:
        with self._subs_lock:
            self._subscribers.pop(ws, None)

    @property
    def client_count(self) -> int:
        with self._subs_lock:
            return len(self._subscribers)

    def last_packet_age_ms(self) -> int | None:
        if self.last_publish_ts_ms is None:
            return None
        return int(time.time() * 1000) - self.last_publish_ts_ms
