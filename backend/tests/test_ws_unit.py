"""Unit tests for WS helpers that need neither MySQL nor Redis."""
import asyncio

import pytest

from app.config import settings
from app.ws.hub import Connection
from app.ws.ops import process_op
from app.ws.router import origin_allowed


class FakeWebSocket:
    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.closed: int | None = None

    async def send_json(self, data: dict) -> None:
        self.sent.append(data)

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
