"""WebSocket write operations: auth, idempotency, DB transaction, seq + broadcast.

The DB logic itself stays in ``card_service`` (shared with the REST compatibility
endpoints); this module adds the WS-only concerns: re-checking the session,
``opId`` idempotency in Redis, emitting the broadcast event and replying with
``op.ack`` / ``op.error`` to the originating connection.
"""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from app.db import AsyncSessionLocal
from app.errors import AppError
from app.redis_client import redis_client
from app.services import auth_service, card_service, realtime

if TYPE_CHECKING:  # pragma: no cover
    from app.ws.hub import Connection

logger = logging.getLogger("app.ws.ops")

OP_TYPES = {"card.create", "card.update", "card.move", "card.like"}


def _op_key(user_id: int, op_id: str) -> str:
    return f"op:{user_id}:{op_id}"


def _send_error(conn: "Connection", op_id: str | None, op_type: str | None, code: str, message: str) -> None:
    conn.enqueue(
        {
            "type": "op.error",
            "opId": op_id,
            "opType": op_type,
            "code": code,
            "message": message,
        }
    )


def _replay(conn: "Connection", raw: str) -> None:
    try:
        record = json.loads(raw)
    except (TypeError, ValueError):
        _send_error(conn, None, None, "CONFLICT", "操作正在处理中，请稍后重试")
        return
    if record.get("ok"):
        result = record.get("result") or {}
        conn.enqueue(
            {
                "type": "op.ack",
                "opId": record.get("opId"),
                "opType": record.get("opType"),
                "result": result,
            }
        )
    else:
        error = record.get("error") or {}
        conn.enqueue(error)


async def process_op(conn: "Connection", data: dict) -> None:
    op_type = data.get("type")
    op_id = data.get("opId")
    if op_type not in OP_TYPES:
        _send_error(conn, op_id if isinstance(op_id, str) else None, None, "VALIDATION", "不支持的操作")
        return
    if not isinstance(op_id, str) or not (1 <= len(op_id) <= 64):
        _send_error(conn, None, op_type, "VALIDATION", "缺少操作标识 opId")
        return

    # The cached user came from the handshake cookie; re-check the session on every
    # write so that logging out in another tab invalidates open sockets immediately.
    if conn.user is None or not conn.token:
        _send_error(conn, op_id, op_type, "UNAUTHENTICATED", "请先登录")
        return
    session_user_id = await auth_service.get_session_user_id(conn.token)
    if session_user_id != conn.user.id:
        _send_error(conn, op_id, op_type, "UNAUTHENTICATED", "登录已失效，请重新登录")
        return
    user = conn.user

    key = _op_key(user.id, op_id)
    acquired = await redis_client.set(key, realtime.OP_PENDING, nx=True, ex=realtime.OP_TTL)
    if not acquired:
        stored = await redis_client.get(key)
        if stored and stored != realtime.OP_PENDING:
            _replay(conn, stored)
        else:
            _send_error(conn, op_id, op_type, "CONFLICT", "操作正在处理中，请稍后重试")
        return

    try:
        async with AsyncSessionLocal() as db:
            event = await _execute(db, op_type, user, data, op_id)
    except AppError as exc:
        error = {
            "type": "op.error",
            "opId": op_id,
            "opType": op_type,
            "code": exc.code,
            "message": exc.message,
        }
        try:
            await redis_client.set(
                key,
                json.dumps({"ok": False, "opId": op_id, "opType": op_type, "error": error}, ensure_ascii=False),
                ex=realtime.OP_TTL,
            )
        except Exception:  # pragma: no cover
            logger.exception("op_store_failed", extra={"event": "op_store_failed", "opType": op_type})
        conn.enqueue(error)
        return
    except Exception:
        logger.exception(
            "op_failed",
            extra={"event": "op_failed", "opType": op_type, "opId": op_id, "userId": user.id},
        )
        try:
            await redis_client.delete(key)
        except Exception:  # pragma: no cover
            pass
        _send_error(conn, op_id, op_type, "INTERNAL", "服务异常，请稍后重试")
        return

    try:
        await redis_client.set(
            key,
            json.dumps({"ok": True, "opId": op_id, "opType": op_type, "result": event}, ensure_ascii=False),
            ex=realtime.OP_TTL,
        )
    except Exception:  # pragma: no cover
        logger.exception("op_store_failed", extra={"event": "op_store_failed", "opType": op_type})
    conn.enqueue({"type": "op.ack", "opId": op_id, "opType": op_type, "result": event})


async def _execute(db, op_type: str, user, data: dict, op_id: str) -> dict:
    if op_type == "card.create":
        content = data.get("contentHtml")
        if not isinstance(content, str):
            content = ""
        card, meta = await card_service.create_card(db, user, data.get("x"), data.get("y"), content)
        return await realtime.emit_event("card.created", {"card": card, "meta": meta}, op_id, user.id)

    card_id = data.get("cardId")
    if not isinstance(card_id, str) or not card_id:
        raise AppError(404, "NOT_FOUND", "评论不存在")

    if op_type == "card.update":
        content = data.get("contentHtml")
        if not isinstance(content, str):
            content = ""
        card, meta = await card_service.update_card(db, user, card_id, content)
        return await realtime.emit_event("card.updated", {"card": card, "meta": meta}, op_id, user.id)

    if op_type == "card.move":
        card, meta = await card_service.move_card(db, user, card_id, data.get("x"), data.get("y"))
        return await realtime.emit_event(
            "card.moved",
            {
                "id": card["id"],
                "x": card["x"],
                "y": card["y"],
                "updatedAt": card["updatedAt"],
                "meta": meta,
            },
            op_id,
            user.id,
        )

    # card.like
    result, meta = await card_service.toggle_like(db, user, card_id)
    return await realtime.emit_event("card.like", {**result, "meta": meta}, op_id, user.id)
