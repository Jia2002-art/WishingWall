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


def encode_event(event: dict) -> str:
    """Compact JSON shared by every connection on the instance."""
    return json.dumps(event, ensure_ascii=False, separators=(",", ":"))


def _as_bytes(payload: str | bytes) -> bytes:
    return payload.encode("utf-8") if isinstance(payload, str) else payload


class Connection:
    """One browser socket with an ordered outbound queue and pre-snapshot buffer."""

    def __init__(self, ws: "WebSocket", conn_id: str, user: "User | None", token: str | None):
        self.ws = ws
        self.conn_id = conn_id
        self.user = user
        self.token = token
        # Queue holds pre-serialized UTF-8 JSON bytes so each broadcast is encoded
        # once per instance (not once per connection), and the writer can hand the
        # bytes straight to ``send_bytes`` without re-encoding per socket. The cap
        # is a safety valve for stalled consumers (see ``_mark_overflow``).
        self.queue: asyncio.Queue[bytes | None] = asyncio.Queue(
            maxsize=max(1, settings.ws_outbox_max)
        )
        self.ready = False
        self.buffer: list[bytes] = []
        self.overflowed = False
        self.last_seen = 0.0

    def enqueue(self, event: dict | None) -> None:
        if event is None:
            # Shutdown sentinel: never raise from a cleanup path.
            if self.overflowed:
                return
            try:
                self.queue.put_nowait(None)
            except asyncio.QueueFull:
                self._mark_overflow()
            return
        self.enqueue_raw(encode_event(event).encode("utf-8"))

    def enqueue_raw(self, payload: str | bytes) -> None:
        if self.overflowed:
            return
        try:
            self.queue.put_nowait(_as_bytes(payload))
        except asyncio.QueueFull:
            self._mark_overflow()

    def deliver(self, event: dict) -> None:
        self.deliver_raw(encode_event(event).encode("utf-8"))

    def deliver_raw(self, payload: str | bytes) -> None:
        if self.overflowed:
            return
        data = _as_bytes(payload)
        if self.ready:
            self.enqueue_raw(data)
            return
        if len(self.buffer) >= max(1, settings.ws_outbox_max):
            self.buffer.clear()
            self._mark_overflow()
            return
        self.buffer.append(data)

    def flush_buffered(self) -> None:
        self.ready = True
        buffered = self.buffer
        self.buffer = []
        if self.overflowed:
            return
        for payload in buffered:
            self.enqueue_raw(payload)
            if self.overflowed:
                return

    def _mark_overflow(self) -> None:
        """Drop outbound state and schedule the writer to close the socket."""
        if self.overflowed:
            return
        self.overflowed = True
        logger.warning(
            "ws_outbox_overflow",
            extra={
                "event": "ws_outbox_overflow",
                "connId": self.conn_id,
                "userId": self.user.id if self.user else None,
                "limit": settings.ws_outbox_max,
            },
        )
        # If the writer is parked on an empty queue (buffer overflow before the
        # snapshot flushed), wake it so it can close the socket.
        try:
            self.queue.put_nowait(None)
        except asyncio.QueueFull:
            pass

    async def writer(self) -> None:
        """Send queued frames in order, coalescing whatever is already waiting.

        A lone queued payload goes out as a single JSON object frame (unchanged
        behaviour). When the queue has a backlog — i.e. the event loop is the
        bottleneck — up to ``ws_batch_max`` payloads / ``ws_batch_max_bytes``
        bytes are joined into one JSON array frame. No waiting is introduced:
        we only drain items that are already in hand, so latency under light
        load is unaffected while saturated sends drop by the batch factor.
        """
        batch_max = max(1, settings.ws_batch_max)
        batch_max_bytes = max(1024, settings.ws_batch_max_bytes)
        carry: bytes | None = None
        try:
            while True:
                if carry is not None:
                    payload, carry = carry, None
                else:
                    payload = await self.queue.get()
                if self.overflowed:
                    await self._close_overloaded()
                    return
                if payload is None:
                    return
                batch = [payload]
                total_bytes = len(payload)
                stop = False
                while len(batch) < batch_max:
                    if self.overflowed:
                        await self._close_overloaded()
                        return
                    try:
                        nxt = self.queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                    if nxt is None:
                        stop = True
                        break
                    if total_bytes + len(nxt) > batch_max_bytes:
                        # Keep order: this payload leads the next frame.
                        carry = nxt
                        break
                    batch.append(nxt)
                    total_bytes += len(nxt)
                if len(batch) == 1:
                    await self.ws.send_bytes(batch[0])
                else:
                    await self.ws.send_bytes(b"[" + b",".join(batch) + b"]")
                if stop:
                    return
        except asyncio.CancelledError:
            raise
        except Exception:
            # Disconnect is handled by the receive loop; stop writing quietly.
            return

    async def _close_overloaded(self) -> None:
        try:
            await self.ws.close(code=1013)
        except Exception:
            pass


class Hub:
    def __init__(self) -> None:
        self.conns: dict[str, Connection] = {}
        self._tasks: list[asyncio.Task] = []
        self._stop = asyncio.Event()
        self._last_online: list[dict] = []
        self._presence_wake = asyncio.Event()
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
            asyncio.create_task(self._presence_loop(), name="ws-presence-broadcast"),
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
        self.broadcast_raw(encode_event(event).encode("utf-8"))

    def broadcast_raw(self, payload: str | bytes) -> None:
        # Encode once for the whole instance; each connection receives the same
        # immutable bytes (UTF-8, no per-socket str.encode inside send_text).
        data = _as_bytes(payload)
        for conn in list(self.conns.values()):
            conn.deliver_raw(data)

    def apply_user_update(self, event: dict) -> None:
        """Refresh cached handshake users so later WS writes carry the new profile."""
        try:
            user_id = int(event.get("userId"))
        except (TypeError, ValueError):
            return
        nickname = event.get("nickname")
        avatar = event.get("avatar")
        if not isinstance(nickname, str) or not isinstance(avatar, dict):
            return
        avatar_type = avatar.get("type")
        avatar_value = avatar.get("value")
        for conn in list(self.conns.values()):
            if conn.user is None or conn.user.id != user_id:
                continue
            conn.user.nickname = nickname
            if isinstance(avatar_type, str):
                conn.user.avatar_type = avatar_type
            if isinstance(avatar_value, str):
                conn.user.avatar_value = avatar_value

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
                            if not isinstance(data, str):
                                data = data.decode("utf-8", "replace")
                            try:
                                event = json.loads(data)
                            except (TypeError, ValueError):
                                logger.warning("ws_bad_event", extra={"event": "ws_bad_event"})
                                continue
                            if isinstance(event, dict) and event.get("type") == "user.updated":
                                self.apply_user_update(event)
                            # Fan out the exact Redis payload; no per-connection re-encoding.
                            self.broadcast_raw(data)
                        elif channel == realtime.PRESENCE_CHANNEL:
                            # A wave of connects/disconnects publishes one wake-up
                            # each; coalesce them in _presence_loop so presence
                            # broadcasts do not flood every connection.
                            self._presence_wake.set()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("ws_subscribe_error", extra={"event": "ws_subscribe_error"})
                try:
                    await asyncio.sleep(1.0)
                except asyncio.CancelledError:
                    raise

    async def _presence_loop(self) -> None:
        """Broadcast the online list at most once per debounce window."""
        while not self._stop.is_set():
            try:
                await self._presence_wake.wait()
                self._presence_wake.clear()
                await asyncio.sleep(settings.ws_presence_debounce)
                # Fold every change that arrived during the debounce window into
                # the single broadcast below.
                self._presence_wake.clear()
                await self.broadcast_presence()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(
                    "presence_broadcast_failed",
                    extra={"event": "presence_broadcast_failed"},
                )
                try:
                    await asyncio.sleep(0.5)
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
