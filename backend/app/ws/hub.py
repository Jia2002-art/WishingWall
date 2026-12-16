"""WebSocket hub: per-instance connection registry + Redis Pub/Sub fan-out.

Every write publishes to ``wall:events``; *all* instances (including the one
that handled the write) consume the channel and fan out to their local
connections. This single path keeps event ordering identical everywhere.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING

from app.config import settings
from app.redis_client import redis_client
from app.services import realtime

if TYPE_CHECKING:  # pragma: no cover
    from fastapi import WebSocket

    from app.models import User

logger = logging.getLogger("app.ws.hub")


class Connection:
    """One browser socket with an ordered outbound queue and pre-snapshot buffer."""

    def __init__(self, ws: "WebSocket", conn_id: str, user: "User | None", token: str | None):
        self.ws = ws
        self.conn_id = conn_id
        self.user = user
        self.token = token
        self.queue: asyncio.Queue[dict | None] = asyncio.Queue()
        self.ready = False
        self.buffer: list[dict] = []
        self.last_seen = 0.0

    def enqueue(self, event: dict) -> None:
        self.queue.put_nowait(event)

    def deliver(self, event: dict) -> None:
        if self.ready:
            self.enqueue(event)
        else:
            self.buffer.append(event)

    def flush_buffered(self) -> None:
        self.ready = True
        buffered = self.buffer
        self.buffer = []
        for event in buffered:
            self.enqueue(event)

    async def writer(self) -> None:
        try:
            while True:
                event = await self.queue.get()
                if event is None:
                    return
                await self.ws.send_json(event)
        except asyncio.CancelledError:
            raise
        except Exception:
            # Disconnect is handled by the receive loop; stop writing quietly.
            return


class Hub:
    def __init__(self) -> None:
        self.conns: dict[str, Connection] = {}
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()
        self._last_online: list[dict] = []
        self._started = False

    # ---------------------------------------------------------------- lifecycle

    async def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._stop.clear()
        await realtime.ensure_epoch()
        self._last_online = await realtime.compute_online()
        self._tasks = [
            asyncio.create_task(self._subscribe_loop(), name="ws-subscribe"),
            asyncio.create_task(self._reconcile_loop(), name="ws-presence-reconcile"),
        ]
        logger.info("ws_hub_started", extra={"event": "ws_hub_started"})

    async def stop(self) -> None:
        if not self._started:
            return
        self._started = False
        self._stop.set()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        for conn in list(self.conns.values()):
            conn.enqueue(None)

    # ---------------------------------------------------------------- registry

    def register(self, conn: Connection) -> None:
        self.conns[conn.conn_id] = conn

    def unregister(self, conn: Connection) -> None:
        self.conns.pop(conn.conn_id, None)

    @property
    def local_connection_count(self) -> int:
        return len(self.conns)

    def broadcast(self, event: dict) -> None:
        for conn in list(self.conns.values()):
            conn.deliver(event)

    # ---------------------------------------------------------------- presence

    async def broadcast_presence(self) -> None:
        online = await realtime.compute_online()
        self._last_online = online
        seq, epoch = await realtime.read_seq_epoch()
        self.broadcast(
            {"type": "presence.updated", "online": online, "seq": seq, "epoch": epoch}
        )

    # ---------------------------------------------------------------- loops

    async def _subscribe_loop(self) -> None:
        while not self._stop.is_set():
            try:
                async with redis_client.pubsub() as pubsub:
                    await pubsub.subscribe(realtime.EVENTS_CHANNEL, realtime.PRESENCE_CHANNEL)
                    while not self._stop.is_set():
                        message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                        if message is None:
                            continue
                        channel = message.get("channel")
                        data = message.get("data")
                        if channel == realtime.EVENTS_CHANNEL:
                            try:
                                event = json.loads(data)
                            except (TypeError, ValueError):
                                logger.warning("ws_bad_event", extra={"event": "ws_bad_event"})
                                continue
                            self.broadcast(event)
                        elif channel == realtime.PRESENCE_CHANNEL:
                            try:
                                await self.broadcast_presence()
                            except Exception:
                                logger.exception(
                                    "presence_broadcast_failed",
                                    extra={"event": "presence_broadcast_failed"},
                                )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("ws_subscribe_error", extra={"event": "ws_subscribe_error"})
                try:
                    await asyncio.sleep(1.0)
                except asyncio.CancelledError:
                    raise

    async def _reconcile_loop(self) -> None:
        """Every 5s recompute online set; covers instances that crashed before cleaning up."""
        while not self._stop.is_set():
            try:
                await asyncio.sleep(settings.ws_presence_reconcile)
            except asyncio.CancelledError:
                raise
            if self._stop.is_set():
                break
            try:
                online = await realtime.compute_online()
                if online != self._last_online:
                    self._last_online = online
                    seq, epoch = await realtime.read_seq_epoch()
                    self.broadcast(
                        {"type": "presence.updated", "online": online, "seq": seq, "epoch": epoch}
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("presence_reconcile_error", extra={"event": "presence_reconcile_error"})


hub = Hub()
