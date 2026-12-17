"""Unit tests for WS helpers that need neither MySQL nor Redis."""
import asyncio
import json

import pytest

from app.config import settings
from app.ws.hub import Connection, Hub, encode_event
from app.ws.ops import process_op
from app.ws.router import origin_allowed


class FakeWebSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.closed: int | None = None

    async def send_json(self, data: dict) -> None:
        self.sent.append(data)

    async def send_text(self, data: str) -> None:
        self.sent.append(json.loads(data))

    async def close(self, code: int = 1000) -> None:
        self.closed = code


def test_origin_whitelist() -> None:
    assert origin_allowed(settings.web_origin) is True
    assert origin_allowed(settings.web_origin + "/") is True
    assert origin_allowed("http://localhost:5173") is True
    assert origin_allowed("http://evil.example.com") is False
    assert origin_allowed("http://localhost:8088.evil.com") is False
    assert origin_allowed(None) is False
    assert origin_allowed("") is False


async def test_connection_buffers_broadcasts_until_ready() -> None:
    ws = FakeWebSocket()
    conn = Connection(ws, "c1", None, None)
    conn.deliver({"type": "card.moved", "seq": 5})
    conn.deliver({"type": "card.moved", "seq": 6})
    assert ws.sent == []

    writer = asyncio.create_task(conn.writer())
    conn.enqueue({"type": "sync.snapshot", "seq": 4})
    conn.flush_buffered()
    await asyncio.sleep(0.05)
    conn.enqueue(None)
    await writer

    assert [m["type"] for m in ws.sent] == ["sync.snapshot", "card.moved", "card.moved"]
    assert [m.get("seq") for m in ws.sent] == [4, 5, 6]


async def test_process_op_rejects_bad_frames_without_touching_storage() -> None:
    ws = FakeWebSocket()
    guest = Connection(ws, "c2", None, None)
    writer = asyncio.create_task(guest.writer())

    await process_op(guest, {"type": "nope", "opId": "x"})
    await process_op(guest, {"type": "card.create"})
    await process_op(guest, {"type": "card.create", "opId": "op-1", "x": 1, "y": 1, "contentHtml": "hi"})
    await asyncio.sleep(0.05)
    guest.enqueue(None)
    await writer

    assert [m["type"] for m in ws.sent] == ["op.error", "op.error", "op.error"]
    assert [m["code"] for m in ws.sent] == ["VALIDATION", "VALIDATION", "UNAUTHENTICATED"]
    assert ws.sent[0]["opId"] == "x"
    assert ws.sent[1]["opId"] is None
    assert ws.sent[2]["opId"] == "op-1"


async def test_hub_coalesces_presence_wakeups(monkeypatch: pytest.MonkeyPatch) -> None:
    hub = Hub()
    calls: list[float] = []

    async def fake_broadcast_presence() -> None:
        calls.append(asyncio.get_running_loop().time())

    monkeypatch.setattr(hub, "broadcast_presence", fake_broadcast_presence)
    monkeypatch.setattr(settings, "ws_presence_debounce", 0.05)
    task = asyncio.create_task(hub._presence_loop())
    try:
        for _ in range(5):
            hub._presence_wake.set()
            await asyncio.sleep(0.005)
        await asyncio.sleep(0.2)
        assert len(calls) == 1
        # A later wake-up still produces a fresh broadcast after the first batch.
        hub._presence_wake.set()
        await asyncio.sleep(0.15)
        assert len(calls) == 2
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_encode_event_is_compact_utf8_json() -> None:
    text = encode_event({"type": "card.moved", "x": 1, "meta": {"name": "墙"}})
    assert text == '{"type":"card.moved","x":1,"meta":{"name":"墙"}}'
    assert json.loads(text)["meta"]["name"] == "墙"


async def test_slow_consumer_closed_when_outbox_overflows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ws_outbox_max", 2)
    ws = FakeWebSocket()
    conn = Connection(ws, "slow", None, None)
    conn.flush_buffered()
    writer = asyncio.create_task(conn.writer())
    # The writer cannot run until we yield, so the queue fills immediately.
    for i in range(10):
        conn.deliver({"type": "card.moved", "seq": i})
    assert conn.overflowed is True
    await asyncio.wait_for(writer, timeout=1.0)
    assert ws.closed == 1013
    # Dropped frames are not sent; the client resyncs from its next snapshot.
    assert len(ws.sent) < 10


async def test_buffer_overflow_before_snapshot_closes_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "ws_outbox_max", 2)
    ws = FakeWebSocket()
    conn = Connection(ws, "buffered", None, None)
    writer = asyncio.create_task(conn.writer())
    for i in range(5):
        conn.deliver({"type": "card.moved", "seq": i})
    assert conn.overflowed is True
    conn.flush_buffered()
    await asyncio.wait_for(writer, timeout=1.0)
    assert ws.closed == 1013
    assert ws.sent == []


async def test_hub_refreshes_cached_user_on_profile_update() -> None:
    from types import SimpleNamespace

    hub = Hub()
    user = SimpleNamespace(id=7, nickname="旧名", avatar_type="letter", avatar_value="1")
    other = SimpleNamespace(id=8, nickname="别人", avatar_type="letter", avatar_value="2")
    conn = Connection(FakeWebSocket(), "c1", user, "tok")
    conn_other = Connection(FakeWebSocket(), "c2", other, "tok")
    hub.register(conn)
    hub.register(conn_other)

    hub.apply_user_update(
        {
            "type": "user.updated",
            "userId": 7,
            "nickname": "新名",
            "avatar": {"type": "image", "value": "abc.png", "url": "/api/static/uploads/avatars/abc.png"},
        }
    )

    assert user.nickname == "新名"
    assert user.avatar_type == "image"
    assert user.avatar_value == "abc.png"
    assert other.nickname == "别人"
    # Malformed events are ignored safely.
    hub.apply_user_update({"type": "user.updated", "userId": "x"})
    hub.apply_user_update({"type": "user.updated", "userId": 7, "nickname": 1})
    assert user.nickname == "新名"
