"""WebSocket endpoint ``/ws``: origin check, cookie auth, snapshot, heartbeat, ops."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.config import settings
from app.db import AsyncSessionLocal
from app.models import User
from app.services import auth_service, realtime
from app.ws import ops
from app.ws.hub import Connection, hub

logger = logging.getLogger("app.ws.router")

router = APIRouter()


def origin_allowed(origin: str | None) -> bool:
    if not origin:
        return False
    return origin.rstrip("/") in settings.allowed_origins


async def _resolve_user(websocket: WebSocket) -> tuple[User | None, str | None]:
    token = websocket.cookies.get(settings.cookie_name)
    if not token:
        return None, None
    user_id = await auth_service.get_session_user_id(token)
    if user_id is None:
        return None, token
    async with AsyncSessionLocal() as db:
        user = await db.get(User, user_id)
    return user, token


async def _heartbeat(conn: Connection) -> None:
    """Send app-level ping every 15s and close the socket after 60s without a pong."""
    now = time.monotonic()
    next_ping = now + settings.ws_ping_interval
    next_refresh = now + settings.ws_presence_refresh
    try:
        while True:
            now = time.monotonic()
            deadline = conn.last_seen + settings.ws_pong_timeout
            if now >= deadline:
                logger.info(
                    "ws_pong_timeout",
                    extra={
                        "event": "ws_pong_timeout",
                        "connId": conn.conn_id,
                        "userId": conn.user.id if conn.user else None,
                    },
                )
                try:
                    await conn.ws.close(code=4001)
                except Exception:
                    pass
                return
            if now >= next_ping:
                conn.enqueue({"type": "ping", "ts": int(now * 1000)})
                next_ping = now + settings.ws_ping_interval
            if conn.user is not None and now >= next_refresh:
                try:
                    await realtime.refresh_presence(conn.conn_id, settings.ws_presence_ttl)
                except Exception:
                    logger.exception("presence_refresh_failed", extra={"event": "presence_refresh_failed"})
                next_refresh = now + settings.ws_presence_refresh
            wait_until = min(next_ping, next_refresh, deadline)
            await asyncio.sleep(max(0.01, wait_until - time.monotonic()))
    except asyncio.CancelledError:
        raise


@router.websocket("/ws")
async def wall_socket(websocket: WebSocket) -> None:
    origin = websocket.headers.get("origin")
    if not origin_allowed(origin):
        logger.warning(
            "ws_origin_rejected",
            extra={"event": "ws_origin_rejected", "origin": origin},
        )
        await websocket.close(code=4403)
        return

    user, token = await _resolve_user(websocket)
    await websocket.accept()

    conn_id = uuid.uuid4().hex
    conn = Connection(websocket, conn_id, user, token)
    conn.last_seen = time.monotonic()
    hub.register(conn)
    writer_task = asyncio.create_task(conn.writer(), name=f"ws-writer-{conn_id[:8]}")
    heartbeat_task: asyncio.Task | None = None

    if user is not None:
        try:
            await realtime.register_presence(conn_id, user, settings.ws_presence_ttl)
        except Exception:
            logger.exception("presence_register_failed", extra={"event": "presence_register_failed"})

    try:
        try:
            async with AsyncSessionLocal() as db:
                snapshot = await realtime.build_snapshot(db, user)
        except Exception:
            logger.exception("ws_snapshot_failed", extra={"event": "ws_snapshot_failed"})
            await websocket.close(code=1011)
            return

        conn.enqueue(snapshot)
        conn.flush_buffered()
        if user is not None:
            try:
                await realtime.publish_presence_change()
            except Exception:
                logger.exception("presence_publish_failed", extra={"event": "presence_publish_failed"})

        heartbeat_task = asyncio.create_task(_heartbeat(conn), name=f"ws-heartbeat-{conn_id[:8]}")
        logger.info(
            "ws_connected",
            extra={
                "event": "ws_connected",
                "connId": conn_id,
                "userId": user.id if user else None,
                "localConns": hub.local_connection_count,
            },
        )

        while True:
            text = await websocket.receive_text()
            conn.last_seen = time.monotonic()
            try:
                data = json.loads(text)
            except (TypeError, ValueError):
                conn.enqueue({"type": "error", "code": "VALIDATION", "message": "消息格式不合法"})
                continue
            if not isinstance(data, dict):
                conn.enqueue({"type": "error", "code": "VALIDATION", "message": "消息格式不合法"})
                continue
            message_type = data.get("type")
            if message_type in ("pong", "ping"):
                if message_type == "ping":
                    conn.enqueue({"type": "pong"})
                continue
            if message_type == "sync.request":
                try:
                    async with AsyncSessionLocal() as db:
                        snapshot = await realtime.build_snapshot(db, conn.user)
                    conn.enqueue(snapshot)
                except Exception:
                    logger.exception("ws_resync_failed", extra={"event": "ws_resync_failed"})
                    conn.enqueue({"type": "error", "code": "INTERNAL", "message": "同步失败，请稍后重试"})
                continue
            if message_type in ops.OP_TYPES:
                await ops.process_op(conn, data)
                continue
            conn.enqueue({"type": "error", "code": "VALIDATION", "message": "未知消息类型"})
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.info(
            "ws_closed_with_error",
            extra={
                "event": "ws_closed_with_error",
                "connId": conn_id,
                "userId": user.id if user else None,
            },
        )
    finally:
        if heartbeat_task is not None:
            heartbeat_task.cancel()
            try:
                await heartbeat_task
            except (asyncio.CancelledError, Exception):
                pass
        hub.unregister(conn)
        conn.enqueue(None)
        try:
            await asyncio.wait_for(writer_task, timeout=1.0)
        except (asyncio.TimeoutError, asyncio.CancelledError, Exception):
            writer_task.cancel()
        if user is not None:
            try:
                await realtime.remove_presence(conn_id)
                await realtime.publish_presence_change()
            except Exception:
                logger.exception("presence_remove_failed", extra={"event": "presence_remove_failed"})
        logger.info(
            "ws_disconnected",
            extra={
                "event": "ws_disconnected",
                "connId": conn_id,
                "userId": user.id if user else None,
                "localConns": hub.local_connection_count,
            },
        )
