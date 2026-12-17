"""Realtime integration tests (requires MySQL + Redis).

These drive the exact building blocks used by ``/ws``: fake sockets attached to
one or two ``Hub`` instances sharing Redis Pub/Sub, the real op processor, real
MySQL transactions and the presence keys. Two hubs in one process behave like
two API instances because they each own a separate Pub/Sub subscription and
connection registry.

Run with:
    RUN_INTEGRATION=1 docker compose exec api pytest -q
"""
import asyncio
import json
import os
import time
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from app.config import settings
from app.db import AsyncSessionLocal
from app.main import app
from app.models import Card, Like, User
from app.redis_client import redis_client
from app.services import auth_service, realtime
from app.ws import ops
from app.ws.hub import Connection, Hub
from app.ws.router import _heartbeat

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1 with MySQL and Redis available",
)


class FakeWebSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.frames: list[bytes] = []
        self.closed: int | None = None

    async def send_json(self, data: dict) -> None:
        self.sent.append(data)

    async def send_text(self, data: str) -> None:
        self.sent.append(json.loads(data))

    async def send_bytes(self, data: bytes) -> None:
        self.frames.append(data)
        parsed = json.loads(data.decode("utf-8"))
        if isinstance(parsed, list):
            self.sent.extend(parsed)
        else:
            self.sent.append(parsed)

    async def close(self, code: int = 1000) -> None:
        self.closed = code


# ---------------------------------------------------------------- helpers


async def _register(prefix: str = "itws") -> tuple[User, str]:
    username = f"{prefix}_{uuid.uuid4().hex[:8]}"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        resp = await client.post("/api/auth/register", json={"username": username, "password": "secret123"})
        assert resp.status_code == 201, resp.text
        token = resp.cookies.get(settings.cookie_name)
        user_id = resp.json()["user"]["id"]
    assert token
    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
    assert user is not None
    return user, token


async def _connect(hub: Hub, user: User | None, token: str | None = None):
    ws = FakeWebSocket()
    conn = Connection(ws, uuid.uuid4().hex, user, token)
    conn.last_seen = time.monotonic()
    hub.register(conn)
    writer = asyncio.create_task(conn.writer())
    if user is not None:
        await realtime.register_presence(conn.conn_id, user, settings.ws_presence_ttl)
    async with AsyncSessionLocal() as db:
        snapshot = await realtime.build_snapshot(db, user)
    conn.enqueue(snapshot)
    conn.flush_buffered()
    if user is not None:
        await realtime.publish_presence_change()
    return conn, ws, writer


async def _close(hub: Hub, conn: Connection, writer: asyncio.Task) -> None:
    hub.unregister(conn)
    conn.enqueue(None)
    try:
        await asyncio.wait_for(writer, timeout=1.0)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        writer.cancel()
    if conn.user is not None:
        await realtime.remove_presence(conn.conn_id)
        await realtime.publish_presence_change()


async def _wait(ws: FakeWebSocket, predicate, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for index, message in enumerate(ws.sent):
            if predicate(message):
                return ws.sent.pop(index)
        await asyncio.sleep(0.02)
    types = [m.get("type") for m in ws.sent]
    raise AssertionError(f"timed out waiting for message; pending types: {types}")


async def _wait_type(ws: FakeWebSocket, message_type: str, timeout: float = 5.0, **fields) -> dict:
    def matches(message: dict) -> bool:
        if message.get("type") != message_type:
            return False
        for key, value in fields.items():
            if message.get(key) != value:
                return False
        return True

    return await _wait(ws, matches, timeout)


async def _clear(ws: FakeWebSocket) -> None:
    ws.sent.clear()


async def _send_op(conn: Connection, ws: FakeWebSocket, op_type: str, payload: dict, op_id: str | None = None):
    op_id = op_id or f"op-{uuid.uuid4().hex}"
    await ops.process_op(conn, {"type": op_type, "opId": op_id, **payload})
    reply = await _wait(
        ws,
        lambda m: m.get("opId") == op_id and m.get("type") in ("op.ack", "op.error"),
    )
    return op_id, reply


async def _cleanup(user_ids: list[int], card_ids: list[str]) -> None:
    async with AsyncSessionLocal() as db:
        if card_ids:
            await db.execute(delete(Like).where(Like.card_id.in_(card_ids)))
            await db.execute(delete(Card).where(Card.id.in_(card_ids)))
        if user_ids:
            await db.execute(delete(Like).where(Like.user_id.in_(user_ids)))
            await db.execute(delete(User).where(User.id.in_(user_ids)))
        await db.commit()
    for uid in user_ids:
        await redis_client.delete(f"rl:write:{uid}")
        async for key in redis_client.scan_iter(f"op:{uid}:*"):
            await redis_client.delete(key)
    await redis_client.delete("wall:updated_at")


# ---------------------------------------------------------------- tests


async def test_snapshot_ops_broadcast_idempotency_and_permissions() -> None:
    hub_a, hub_b = Hub(), Hub()
    await hub_a.start()
    await hub_b.start()
    user_ids: list[int] = []
    card_ids: list[str] = []
    conns: list[tuple[Hub, Connection, asyncio.Task]] = []
    try:
        user_a, token_a = await _register()
        user_b, token_b = await _register()
        user_ids = [user_a.id, user_b.id]

        guest_conn, guest_ws, guest_writer = await _connect(hub_a, None)
        conns.append((hub_a, guest_conn, guest_writer))
        a_conn, a_ws, a_writer = await _connect(hub_a, user_a, token_a)
        conns.append((hub_a, a_conn, a_writer))
        b_conn, b_ws, b_writer = await _connect(hub_b, user_b, token_b)
        conns.append((hub_b, b_conn, b_writer))

        # First frame of every connection is a full snapshot.
        assert a_ws.sent[0]["type"] == "sync.snapshot"
        snap = a_ws.sent[0]
        assert snap["epoch"]
        assert isinstance(snap["seq"], int)
        assert any(item["userId"] == user_a.id for item in snap["online"])
        assert "likedCardIds" in snap and "cards" in snap
        assert snap["meta"]["total"] == len(snap["cards"])
        base_total = snap["meta"]["total"]
        base_seq = snap["seq"]

        # Presence reaches the guest that connected before A and B.
        presence = await _wait(
            guest_ws,
            lambda m: m.get("type") == "presence.updated"
            and {u["userId"] for u in m.get("online", [])} >= {user_a.id, user_b.id},
        )
        assert all("nickname" in u and "avatar" in u for u in presence["online"])

        # --- create: sanitized, acked to origin, broadcast to everyone (incl. other hub)
        await _clear(guest_ws)
        await _clear(b_ws)
        create_op, reply = await _send_op(
            a_conn,
            a_ws,
            "card.create",
            {"x": 900, "y": 400, "contentHtml": "<b>hello</b><script>alert(1)</script>"},
        )
        assert reply["type"] == "op.ack", reply
        created_event = reply["result"]
        assert created_event["type"] == "card.created"
        assert created_event["opId"] == create_op
        assert created_event["seq"] == base_seq + 1
        card = created_event["card"]
        card_ids.append(card["id"])
        assert card["contentHtml"] == "<b>hello</b>"
        assert card["contentText"] == "hello"
        assert card["author"]["id"] == user_a.id
        assert -4 <= card["rotation"] <= 4
        assert created_event["meta"]["total"] == base_total + 1

        guest_event = await _wait_type(guest_ws, "card.created", seq=base_seq + 1)
        assert guest_event["card"]["id"] == card["id"]
        b_event = await _wait_type(b_ws, "card.created", seq=base_seq + 1)
        assert b_event["card"]["id"] == card["id"]
        # Origin also gets the broadcast copy (single publish/fan-out path).
        origin_copy = await _wait_type(a_ws, "card.created", seq=base_seq + 1)
        assert origin_copy["opId"] == create_op

        # --- opId idempotency: same opId returns the same ack, creates no new card
        await _clear(a_ws)
        await _clear(b_ws)
        await ops.process_op(
            a_conn,
            {"type": "card.create", "opId": create_op, "x": 900, "y": 400, "contentHtml": "duplicate"},
        )
        replay_ack = await _wait_type(a_ws, "op.ack", opId=create_op)
        assert replay_ack["result"]["card"]["id"] == card["id"]
        assert replay_ack["result"]["seq"] == base_seq + 1
        await asyncio.sleep(0.2)
        assert not any(m.get("type") == "card.created" for m in b_ws.sent)
        async with AsyncSessionLocal() as db:
            count = await db.scalar(
                select(func.count()).select_from(Card).where(Card.id == card["id"])
            )
        assert count == 1

        # --- permissions
        _, reply = await _send_op(a_conn, a_ws, "card.like", {"cardId": card["id"]})
        assert reply["type"] == "op.error" and reply["code"] == "FORBIDDEN"
        assert reply["message"] == "不能给自己点赞"

        _, reply = await _send_op(
            b_conn, b_ws, "card.update", {"cardId": card["id"], "contentHtml": "hacked"}
        )
        assert reply["type"] == "op.error" and reply["code"] == "FORBIDDEN"

        _, reply = await _send_op(b_conn, b_ws, "card.move", {"cardId": card["id"], "x": 500, "y": 500})
        assert reply["type"] == "op.error" and reply["code"] == "FORBIDDEN"

        _, reply = await _send_op(b_conn, b_ws, "card.update", {"cardId": "missing-card", "contentHtml": "x"})
        assert reply["type"] == "op.error" and reply["code"] == "NOT_FOUND"

        # --- like toggle broadcast + per-user likedCardIds
        await _clear(a_ws)
        await _clear(b_ws)
        _, reply = await _send_op(b_conn, b_ws, "card.like", {"cardId": card["id"]})
        assert reply["type"] == "op.ack"
        like_event = reply["result"]
        assert like_event["type"] == "card.like"
        assert like_event["cardId"] == card["id"]
        assert like_event["count"] == 1 and like_event["liked"] is True
        assert like_event["actorId"] == user_b.id
        a_like = await _wait_type(a_ws, "card.like", cardId=card["id"])
        assert a_like["count"] == 1 and a_like["actorId"] == user_b.id and a_like["liked"] is True

        async with AsyncSessionLocal() as db:
            snap_b = await realtime.build_snapshot(db, user_b)
            snap_a = await realtime.build_snapshot(db, user_a)
        assert card["id"] in snap_b["likedCardIds"]
        assert card["id"] not in snap_a["likedCardIds"]

        await _clear(a_ws)
        _, reply = await _send_op(b_conn, b_ws, "card.like", {"cardId": card["id"]})
        assert reply["type"] == "op.ack"
        assert reply["result"]["liked"] is False and reply["result"]["count"] == 0
        a_unlike = await _wait_type(a_ws, "card.like", cardId=card["id"])
        assert a_unlike["count"] == 0 and a_unlike["liked"] is False
        async with AsyncSessionLocal() as db:
            snap_b = await realtime.build_snapshot(db, user_b)
        assert card["id"] not in snap_b["likedCardIds"]

        # --- author update broadcasts new content
        await _clear(b_ws)
        _, reply = await _send_op(
            a_conn, a_ws, "card.update", {"cardId": card["id"], "contentHtml": "updated <i>text</i>"}
        )
        assert reply["type"] == "op.ack"
        updated = reply["result"]
        assert updated["type"] == "card.updated"
        assert updated["card"]["contentHtml"] == "updated <i>text</i>"
        assert updated["card"]["contentText"] == "updated text"
        b_updated = await _wait_type(b_ws, "card.updated", seq=updated["seq"])
        assert b_updated["card"]["id"] == card["id"]

        # --- author move is clamped server-side and broadcast with final coordinates
        await _clear(b_ws)
        _, reply = await _send_op(
            a_conn, a_ws, "card.move", {"cardId": card["id"], "x": 99999, "y": 99999}
        )
        assert reply["type"] == "op.ack"
        moved = reply["result"]
        assert moved["type"] == "card.moved"
        assert moved["id"] == card["id"]
        assert moved["x"] == 1670.0
        assert moved["y"] < 1010.0
        b_moved = await _wait_type(b_ws, "card.moved", seq=moved["seq"])
        assert b_moved["x"] == 1670.0 and b_moved["y"] == moved["y"]

        # --- validation errors over the socket
        _, reply = await _send_op(
            a_conn, a_ws, "card.create", {"x": 500, "y": 500, "contentHtml": "字" * 501}
        )
        assert reply["type"] == "op.error" and reply["code"] == "VALIDATION"
        assert "500" in reply["message"]

        _, reply = await _send_op(a_conn, a_ws, "card.create", {"x": 500, "y": 500, "contentHtml": "   "})
        assert reply["type"] == "op.error" and reply["code"] == "VALIDATION"
        assert reply["message"] == "内容不能为空"

        _, reply = await _send_op(
            a_conn, a_ws, "card.create", {"x": "abc", "y": 500, "contentHtml": "ok"}
        )
        assert reply["type"] == "op.error" and reply["code"] == "VALIDATION"

        # --- session revoked (logout elsewhere) invalidates open sockets on next write
        await auth_service.destroy_session(token_a)
        _, reply = await _send_op(a_conn, a_ws, "card.create", {"x": 500, "y": 500, "contentHtml": "nope"})
        assert reply["type"] == "op.error" and reply["code"] == "UNAUTHENTICATED"
    finally:
        for hub, conn, writer in reversed(conns):
            await _close(hub, conn, writer)
        await hub_a.stop()
        await hub_b.stop()
        await _cleanup(user_ids, card_ids)


async def test_like_rate_limit_per_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "write_rate_limit", 3)
    monkeypatch.setattr(settings, "write_rate_window", 10)
    hub = Hub()
    await hub.start()
    user_ids: list[int] = []
    card_ids: list[str] = []
    conns: list[tuple[Hub, Connection, asyncio.Task]] = []
    try:
        user, token = await _register()
        user_ids = [user.id]
        conn, ws, writer = await _connect(hub, user, token)
        conns.append((hub, conn, writer))

        for _ in range(3):
            _, reply = await _send_op(conn, ws, "card.create", {"x": 600, "y": 500, "contentHtml": "hi"})
            assert reply["type"] == "op.ack", reply
            card_ids.append(reply["result"]["card"]["id"])

        _, reply = await _send_op(conn, ws, "card.create", {"x": 600, "y": 500, "contentHtml": "hi again"})
        assert reply["type"] == "op.error"
        assert reply["code"] == "RATE_LIMITED"

        async with AsyncSessionLocal() as db:
            count = await db.scalar(
                select(func.count()).select_from(Card).where(Card.author_id == user.id)
            )
        assert count == 3
    finally:
        for hub_item, conn, writer in reversed(conns):
            await _close(hub_item, conn, writer)
        await hub.stop()
        await _cleanup(user_ids, card_ids)


async def test_presence_dedupe_leave_and_ttl_reconcile(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ws_presence_reconcile", 0.2)
    hub_a, hub_b = Hub(), Hub()
    await hub_a.start()
    await hub_b.start()
    user_ids: list[int] = []
    conns: list[tuple[Hub, Connection, asyncio.Task]] = []
    try:
        user_a, token_a = await _register()
        user_b, token_b = await _register()
        user_ids = [user_a.id, user_b.id]

        observer_conn, observer_ws, observer_writer = await _connect(hub_a, None)
        conns.append((hub_a, observer_conn, observer_writer))
        # Two tabs for A on hub_a, one tab for B on hub_b.
        a1 = await _connect(hub_a, user_a, token_a)
        a2 = await _connect(hub_a, user_a, token_a)
        b1 = await _connect(hub_b, user_b, token_b)
        conns.append((hub_a, a1[0], a1[2]))
        conns.append((hub_a, a2[0], a2[2]))
        conns.append((hub_b, b1[0], b1[2]))

        def online_ids(message: dict) -> list[int]:
            return [u["userId"] for u in message.get("online", [])]

        presence = await _wait(
            observer_ws,
            lambda m: m.get("type") == "presence.updated"
            and set(online_ids(m)) >= {user_a.id, user_b.id},
        )
        # Same user with two tabs is listed once.
        assert online_ids(presence).count(user_a.id) == 1

        await _clear(observer_ws)
        # Closing one of A's tabs keeps A online (other tab still present).
        await _close(hub_a, a1[0], a1[2])
        keep = await _wait(observer_ws, lambda m: m.get("type") == "presence.updated")
        assert user_a.id in online_ids(keep)
        conns.remove((hub_a, a1[0], a1[2]))

        await _clear(observer_ws)
        # Closing the last tab removes A from the online list.
        await _close(hub_a, a2[0], a2[2])
        conns.remove((hub_a, a2[0], a2[2]))
        left = await _wait(
            observer_ws,
            lambda m: m.get("type") == "presence.updated" and user_a.id not in online_ids(m),
        )
        assert user_b.id in online_ids(left)

        await _clear(observer_ws)
        # Simulate an instance crash: B's presence key expires without cleanup.
        await redis_client.delete(realtime.presence_key(b1[0].conn_id))
        reconciled = await _wait(
            observer_ws,
            lambda m: m.get("type") == "presence.updated" and user_b.id not in online_ids(m),
            timeout=4.0,
        )
        assert user_b.id not in online_ids(reconciled)
    finally:
        for hub_item, conn, writer in reversed(conns):
            await _close(hub_item, conn, writer)
        await hub_a.stop()
        await hub_b.stop()
        await _cleanup(user_ids, [])


async def test_reconnect_snapshot_catches_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ws_presence_ttl", 30)
    hub_a, hub_b = Hub(), Hub()
    await hub_a.start()
    await hub_b.start()
    user_ids: list[int] = []
    card_ids: list[str] = []
    conns: list[tuple[Hub, Connection, asyncio.Task]] = []
    try:
        user_a, token_a = await _register()
        user_b, token_b = await _register()
        user_ids = [user_a.id, user_b.id]

        a_conn, a_ws, a_writer = await _connect(hub_a, user_a, token_a)
        conns.append((hub_a, a_conn, a_writer))
        b_conn, b_ws, b_writer = await _connect(hub_b, user_b, token_b)
        conns.append((hub_b, b_conn, b_writer))

        _, reply = await _send_op(
            a_conn, a_ws, "card.create", {"x": 700, "y": 500, "contentHtml": "from A"}
        )
        created = reply["result"]
        card_ids.append(created["card"]["id"])
        event = await _wait_type(b_ws, "card.created", seq=created["seq"])

        # B drops and reconnects: first frame is a fresh snapshot that already
        # includes A's card and the event's seq (no missed changes).
        await _close(hub_b, b_conn, b_writer)
        conns.remove((hub_b, b_conn, b_writer))
        b_conn2, b_ws2, b_writer2 = await _connect(hub_b, user_b, token_b)
        conns.append((hub_b, b_conn2, b_writer2))

        snapshot = await _wait_type(b_ws2, "sync.snapshot")
        assert snapshot["seq"] >= event["seq"]
        assert any(c["id"] == created["card"]["id"] for c in snapshot["cards"])
        assert any(u["userId"] == user_a.id for u in snapshot["online"])
        assert snapshot["meta"]["total"] >= 1
    finally:
        for hub_item, conn, writer in reversed(conns):
            await _close(hub_item, conn, writer)
        await hub_a.stop()
        await hub_b.stop()
        await _cleanup(user_ids, card_ids)


async def test_heartbeat_pings_and_closes_silent_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ws_ping_interval", 0.1)
    monkeypatch.setattr(settings, "ws_pong_timeout", 0.25)
    ws = FakeWebSocket()
    conn = Connection(ws, uuid.uuid4().hex, None, None)
    conn.last_seen = time.monotonic()
    writer = asyncio.create_task(conn.writer())
    heartbeat = asyncio.create_task(_heartbeat(conn))
    try:
        deadline = time.monotonic() + 2.0
        while ws.closed is None and time.monotonic() < deadline:
            await asyncio.sleep(0.02)
        assert ws.closed == 4001
        assert any(m.get("type") == "ping" for m in ws.sent)
    finally:
        heartbeat.cancel()
        conn.enqueue(None)
        try:
            await asyncio.wait_for(writer, timeout=1.0)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            writer.cancel()
        try:
            await heartbeat
        except (asyncio.CancelledError, Exception):
            pass
