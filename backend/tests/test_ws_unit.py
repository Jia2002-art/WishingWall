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


async def test_writer_sends_single_payload_as_plain_object_frame() -> None:
    ws = FakeWebSocket()
    conn = Connection(ws, "c-single", None, None)
    conn.flush_buffered()
    writer = asyncio.create_task(conn.writer())
    conn.enqueue({"type": "card.moved", "seq": 1})
    await asyncio.sleep(0.05)
    conn.enqueue(None)
    await writer

    assert len(ws.frames) == 1
    assert ws.frames[0].startswith(b"{")
    assert ws.sent == [{"type": "card.moved", "seq": 1}]


async def test_writer_coalesces_queued_payloads_into_one_array_frame() -> None:
    ws = FakeWebSocket()
    conn = Connection(ws, "c-batch", None, None)
    conn.flush_buffered()
    # Queue everything before starting the writer so one drain sees the backlog.
    conn.enqueue({"type": "card.moved", "seq": 1})
    conn.enqueue({"type": "card.like", "seq": 2})
    conn.enqueue({"type": "presence.updated", "seq": 2})
    conn.enqueue(None)
    writer = asyncio.create_task(conn.writer())
    await asyncio.wait_for(writer, timeout=1.0)

    assert len(ws.frames) == 1
    assert ws.frames[0].startswith(b"[")
    # UTF-8 bytes on the wire, order preserved, sentinel consumed without a frame.
    assert [m["type"] for m in ws.sent] == ["card.moved", "card.like", "presence.updated"]
    assert [m.get("seq") for m in ws.sent] == [1, 2, 2]


async def test_writer_batch_respects_max_items(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ws_batch_max", 2)
    ws = FakeWebSocket()
    conn = Connection(ws, "c-limit", None, None)
    conn.flush_buffered()
    for i in range(5):
        conn.deliver({"type": "card.moved", "seq": i})
    conn.enqueue(None)
    writer = asyncio.create_task(conn.writer())
    await asyncio.wait_for(writer, timeout=1.0)

    assert len(ws.frames) == 3
    assert [len(json.loads(frame)) if frame.startswith(b"[") else 1 for frame in ws.frames] == [2, 2, 1]
    assert [m["seq"] for m in ws.sent] == [0, 1, 2, 3, 4]


async def test_writer_batch_respects_max_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "ws_batch_max_bytes", 1024)
    ws = FakeWebSocket()
    conn = Connection(ws, "c-bytes", None, None)
    conn.flush_buffered()
    padding = "x" * 600
    for i in range(3):
        conn.deliver({"type": "card.moved", "seq": i, "pad": padding})
    conn.enqueue(None)
    writer = asyncio.create_task(conn.writer())
    await asyncio.wait_for(writer, timeout=1.0)

    # Each event is ~640 bytes; the 1024-byte cap allows at most one per frame
    # once two would exceed it.
    assert [m["seq"] for m in ws.sent] == [0, 1, 2]
    assert all(len(frame) <= 1024 for frame in ws.frames)
    assert len(ws.frames) == 3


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
