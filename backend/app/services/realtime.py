"""Realtime primitives shared by every API instance.

All cross-instance state lives in Redis (SPEC §5):
- ``wall:seq``      global monotonic event sequence (``INCR``)
- ``wall:epoch``    random id rotated when the dataset is reset
- ``wall:events``   Pub/Sub channel carrying business events to every instance
- ``wall:presence`` Pub/Sub ping channel: online set changed, recompute + fan out
- ``presence:conn:{connId}``  per-connection presence entry with TTL 30s
- ``op:{userId}:{opId}``      idempotency record for write operations (TTL 600s)
"""
from __future__ import annotations

import json
import logging
import time
import uuid

from app.config import settings
from app.models import User
from app.redis_client import redis_client
from app.services import avatar_service

logger = logging.getLogger("app.realtime")

SEQ_KEY = "wall:seq"
EPOCH_KEY = "wall:epoch"
EVENTS_CHANNEL = "wall:events"
PRESENCE_CHANNEL = "wall:presence"
PRESENCE_KEY_PREFIX = "presence:conn:"
OP_TTL = 600
OP_PENDING = "PENDING"


# ---------------------------------------------------------------- epoch / seq


async def ensure_epoch() -> str:
    value = await redis_client.get(EPOCH_KEY)
    if value:
        return value
    await redis_client.set(EPOCH_KEY, uuid.uuid4().hex, nx=True)
    return (await redis_client.get(EPOCH_KEY)) or ""


async def rotate_epoch() -> str:
    """Called when demo data is reset: old clients detect the epoch mismatch and resync."""
    epoch = uuid.uuid4().hex
    pipe = redis_client.pipeline()
    pipe.set(EPOCH_KEY, epoch)
    pipe.delete(SEQ_KEY)
    await pipe.execute()
    return epoch


async def current_seq() -> int:
    raw = await redis_client.get(SEQ_KEY)
    try:
        return int(raw) if raw is not None else 0
    except (TypeError, ValueError):
        return 0


async def read_seq_epoch() -> tuple[int, str]:
    """Read the current seq/epoch without allocating a new seq (used by presence)."""
    pipe = redis_client.pipeline()
    pipe.get(SEQ_KEY)
    pipe.get(EPOCH_KEY)
    raw_seq, epoch = await pipe.execute()
    if epoch is None:
        epoch = await ensure_epoch()
    try:
        seq = int(raw_seq) if raw_seq is not None else 0
    except (TypeError, ValueError):
        seq = 0
    return seq, str(epoch)


async def next_seq_and_epoch() -> tuple[int, str]:
    pipe = redis_client.pipeline()
    pipe.incr(SEQ_KEY)
    pipe.get(EPOCH_KEY)
    seq, epoch = await pipe.execute()
    if epoch is None:
        epoch = await ensure_epoch()
    return int(seq), str(epoch)


# ---------------------------------------------------------------- events


async def publish_event(event: dict) -> None:
    payload = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    await redis_client.publish(EVENTS_CHANNEL, payload)


async def emit_event(
    kind: str, fields: dict, op_id: str | None = None, actor_id: int | None = None
) -> dict:
    """Allocate seq, publish the event to every instance and return the wire event."""
    seq, epoch = await next_seq_and_epoch()
    event = {
        "type": kind,
        **fields,
        "seq": seq,
        "epoch": epoch,
        "opId": op_id,
        "actorId": actor_id,
    }
    try:
        await publish_event(event)
    except Exception:  # pragma: no cover - Redis down; data is already committed
        logger.exception("event_publish_failed", extra={"event": "publish_failed", "kind": kind, "seq": seq})
    return event


# ---------------------------------------------------------------- presence


def presence_key(conn_id: str) -> str:
    return f"{PRESENCE_KEY_PREFIX}{conn_id}"


def presence_entry(user: User) -> dict:
    avatar_url = avatar_service.avatar_url(user.avatar_type, user.avatar_value)
    return {
        "userId": user.id,
        "nickname": user.nickname,
        "avatar": {
            "type": user.avatar_type,
            "value": user.avatar_value,
            "url": avatar_url,
        },
    }


async def register_presence(conn_id: str, user: User, ttl: int) -> None:
    entry = {**presence_entry(user), "ts": time.time()}
    await redis_client.set(presence_key(conn_id), json.dumps(entry, ensure_ascii=False), ex=ttl)


async def refresh_presence(conn_id: str, ttl: int) -> None:
    await redis_client.expire(presence_key(conn_id), ttl)


async def remove_presence(conn_id: str) -> None:
    await redis_client.delete(presence_key(conn_id))


async def publish_presence_change() -> None:
    # Payload is only a wake-up ping; each instance recomputes from the presence keys.
    await redis_client.publish(PRESENCE_CHANNEL, str(int(time.time() * 1000)))


async def refresh_user_presence(user: User) -> int:
    """Rewrite nickname/avatar on this user's live presence keys.

    Called after a profile or avatar update so online lists on every instance
    show the new identity immediately instead of waiting for the next reconnect.
    """
    entry = presence_entry(user)
    updated = 0
    async for key in redis_client.scan_iter(match=f"{PRESENCE_KEY_PREFIX}*", count=200):
        raw = await redis_client.get(key)
        if not raw:
            continue
        try:
            data = json.loads(raw)
            if not isinstance(data, dict) or int(data.get("userId", -1)) != user.id:
                continue
        except (TypeError, ValueError):
            continue
        ttl = await redis_client.ttl(key)
        data["nickname"] = entry["nickname"]
        data["avatar"] = entry["avatar"]
        await redis_client.set(
            key,
            json.dumps(data, ensure_ascii=False),
            ex=ttl if ttl and ttl > 0 else settings.ws_presence_ttl,
        )
        updated += 1
    if updated:
        await publish_presence_change()
    return updated


async def compute_online() -> list[dict]:
    """All connected signed-in users, de-duplicated by userId (multi-tab = one person)."""
    keys: list[str] = []
    async for key in redis_client.scan_iter(match=f"{PRESENCE_KEY_PREFIX}*", count=200):
        keys.append(key)
    entries: dict[int, dict] = {}
    for key in keys:
        raw = await redis_client.get(key)
        if not raw:
            continue
        try:
            data = json.loads(raw)
            user_id = int(data["userId"])
        except (ValueError, KeyError, TypeError):
            continue
        ts = float(data.get("ts") or 0)
        previous = entries.get(user_id)
        # Keep the earliest connection of each user so the list order is stable.
        if previous is None or ts < previous["_ts"]:
            entries[user_id] = {
                "userId": user_id,
                "nickname": data.get("nickname") or "",
                "avatar": data.get("avatar") or {},
                "_ts": ts,
            }
    ordered = sorted(entries.values(), key=lambda item: (item["_ts"], item["userId"]))
    return [
        {"userId": item["userId"], "nickname": item["nickname"], "avatar": item["avatar"]}
        for item in ordered
    ]


# ---------------------------------------------------------------- snapshot


async def build_snapshot(db, viewer: User | None) -> dict:
    """Snapshot aligned with the event stream.

    Read epoch + seq *before* the DB query: any write committed after the query
    gets a higher seq and will be applied on top of the snapshot by the client.
    A write committed between the seq read and the DB query is already included
    in the cards and its event (seq > snapshot seq) is idempotent to re-apply.
    """
    from app.services import card_service  # local import avoids a cycle

    epoch = await ensure_epoch()
    seq = await current_seq()
    snap = await card_service.snapshot(db, viewer)
    online = await compute_online()
    return {
        "type": "sync.snapshot",
        "epoch": epoch,
        "seq": seq,
        "cards": snap["cards"],
        "likedCardIds": snap["likedCardIds"],
        "online": online,
        "meta": {"total": snap["total"], "updatedAt": snap["updatedAt"]},
    }
