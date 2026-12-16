"""Card business logic shared by the REST layer (M2) and the WS layer (M3).

Write path is intentionally centralized here so that M3 can call the same
functions from WS handlers and publish the returned payload to Redis.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.emotion import classify_text
from app.errors import AppError
from app.models import Card, Like, User, utcnow
from app.redis_client import redis_client
from app.services import auth_service, richtext
from app.services.card_rules import (
    clamp_card_position,
    estimate_card_height,
    rotation_for,
)
from app.timeutil import iso_utc

logger = logging.getLogger("app.cards")

META_UPDATED_KEY = "wall:updated_at"


# ---------------------------------------------------------------- helpers


def _require_finite(value: float, name: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise AppError(400, "VALIDATION", "坐标不合法") from exc
    if not math.isfinite(number):
        raise AppError(400, "VALIDATION", "坐标不合法")
    return number


def _prepare_content(raw_html: str) -> tuple[str, str]:
    sanitized = richtext.sanitize_html(raw_html)
    text = richtext.html_to_text(sanitized)
    chars = richtext.count_chars(text)
    if chars == 0:
        raise AppError(400, "VALIDATION", "内容不能为空")
    if chars > settings.card_max_chars:
        raise AppError(400, "VALIDATION", f"内容不能超过 {settings.card_max_chars} 字")
    return sanitized, text


def serialize_card(
    card: Card, author: User, like_count: int, liked_by_me: bool = False
) -> dict:
    return {
        "id": card.id,
        "author": auth_service.serialize_user(author),
        "contentHtml": card.content_html,
        "contentText": card.content_text,
        "x": card.x,
        "y": card.y,
        "rotation": card.rotation,
        "emotion": card.emotion,
        "emotionScore": card.emotion_score,
        "createdAt": iso_utc(card.created_at),
        "updatedAt": iso_utc(card.updated_at),
        "likeCount": int(like_count),
        "likedByMe": liked_by_me,
    }


async def _touch_meta(now: datetime) -> str:
    value = iso_utc(now) or ""
    await redis_client.set(META_UPDATED_KEY, value)
    return value


async def get_meta(db: AsyncSession) -> dict:
    total = await db.scalar(select(func.count()).select_from(Card)) or 0
    updated_at = await redis_client.get(META_UPDATED_KEY)
    if updated_at is None:
        latest = await db.scalar(select(func.max(Card.updated_at)))
        updated_at = iso_utc(latest) if latest is not None else None
    return {"total": int(total), "updatedAt": updated_at}


async def _meta_after_write(db: AsyncSession, updated_at: str) -> dict:
    total = await db.scalar(select(func.count()).select_from(Card)) or 0
    return {"total": int(total), "updatedAt": updated_at}


async def enforce_write_rate_limit(user_id: int) -> None:
    """Per-user write limit (30 writes / 10 seconds) shared by REST and WS."""
    key = f"rl:write:{user_id}"
    count = await redis_client.incr(key)
    if count == 1:
        await redis_client.expire(key, settings.write_rate_window)
    if int(count) > settings.write_rate_limit:
        raise AppError(429, "RATE_LIMITED", "操作过于频繁，请稍后再试")


async def _like_count(db: AsyncSession, card_id: str) -> int:
    value = await db.scalar(select(func.count()).select_from(Like).where(Like.card_id == card_id))
    return int(value or 0)


async def _lock_card(db: AsyncSession, card_id: str) -> Card:
    card = await db.scalar(select(Card).where(Card.id == card_id).with_for_update())
    if card is None:
        raise AppError(404, "NOT_FOUND", "评论不存在")
    return card


def _ensure_author(card: Card, user: User, action: str) -> None:
    if card.author_id != user.id:
        logger.warning(
            "card_forbidden",
            extra={
                "event": "card_forbidden",
                "action": action,
                "cardId": card.id,
                "actorId": user.id,
                "authorId": card.author_id,
            },
        )
        raise AppError(403, "FORBIDDEN", "只能操作自己的评论")


# ---------------------------------------------------------------- reads


async def snapshot(db: AsyncSession, viewer: User | None) -> dict:
    like_counts = (
        select(Like.card_id.label("card_id"), func.count().label("cnt"))
        .group_by(Like.card_id)
        .subquery()
    )
    rows = await db.execute(
        select(Card, User, func.coalesce(like_counts.c.cnt, 0).label("like_count"))
        .join(User, User.id == Card.author_id)
        .outerjoin(like_counts, like_counts.c.card_id == Card.id)
        .order_by(Card.created_at.asc(), Card.id.asc())
    )
    liked_ids: set[str] = set()
    if viewer is not None:
        result = await db.scalars(select(Like.card_id).where(Like.user_id == viewer.id))
        liked_ids = set(result.all())

    cards = [
        serialize_card(card, author, int(like_count), card.id in liked_ids)
        for card, author, like_count in rows.all()
    ]
    meta = await get_meta(db)
    return {
        "cards": cards,
        "total": meta["total"],
        "updatedAt": meta["updatedAt"],
        "likedCardIds": sorted(liked_ids),
    }


async def get_card(db: AsyncSession, card_id: str, viewer: User | None) -> dict:
    row = (
        await db.execute(
            select(Card, User).join(User, User.id == Card.author_id).where(Card.id == card_id)
        )
    ).first()
    if row is None:
        raise AppError(404, "NOT_FOUND", "评论不存在")
    card, author = row
    liked = False
    if viewer is not None:
        liked = (
            await db.scalar(
                select(Like.card_id).where(Like.card_id == card_id, Like.user_id == viewer.id)
            )
            is not None
        )
    return serialize_card(card, author, await _like_count(db, card_id), liked)


# ---------------------------------------------------------------- writes


async def create_card(
    db: AsyncSession, user: User, x: float, y: float, content_html: str
) -> tuple[dict, dict]:
    await enforce_write_rate_limit(user.id)
    px = _require_finite(x, "x")
    py = _require_finite(y, "y")
    sanitized, text = _prepare_content(content_html)
    cx, cy = clamp_card_position(px, py, estimate_card_height(text))
    emotion = classify_text(text)

    now = utcnow()
    card_id = str(uuid4())
    card = Card(
        id=card_id,
        author_id=user.id,
        content_html=sanitized,
        content_text=text,
        x=cx,
        y=cy,
        rotation=rotation_for(card_id),
        emotion=emotion.label,
        emotion_score=emotion.score,
        created_at=now,
        updated_at=now,
    )
    db.add(card)
    await db.commit()
    await db.refresh(card)
    updated_at = await _touch_meta(now)
    logger.info(
        "card_created",
        extra={"event": "card_created", "cardId": card_id, "actorId": user.id},
    )
    meta = await _meta_after_write(db, updated_at)
    return serialize_card(card, user, 0, False), meta


async def update_card(
    db: AsyncSession, user: User, card_id: str, content_html: str
) -> tuple[dict, dict]:
    card = await _lock_card(db, card_id)
    _ensure_author(card, user, "update")
    await enforce_write_rate_limit(user.id)
    sanitized, text = _prepare_content(content_html)
    emotion = classify_text(text)
    now = utcnow()
    card.content_html = sanitized
    card.content_text = text
    if card.emotion != emotion.label:
        logger.info(
            "card_emotion_changed",
            extra={
                "event": "card_emotion_changed",
                "cardId": card_id,
                "actorId": user.id,
                "from": card.emotion,
                "to": emotion.label,
            },
        )
    card.emotion = emotion.label
    card.emotion_score = emotion.score
    card.updated_at = now
    await db.commit()
    await db.refresh(card)
    updated_at = await _touch_meta(now)
    liked = (
        await db.scalar(
            select(Like.card_id).where(Like.card_id == card_id, Like.user_id == user.id)
        )
        is not None
    )
    logger.info(
        "card_updated",
        extra={"event": "card_updated", "cardId": card_id, "actorId": user.id},
    )
    meta = await _meta_after_write(db, updated_at)
    return (
        serialize_card(card, user, await _like_count(db, card_id), liked),
        meta,
    )


async def move_card(
    db: AsyncSession, user: User, card_id: str, x: float, y: float
) -> tuple[dict, dict]:
    card = await _lock_card(db, card_id)
    _ensure_author(card, user, "move")
    await enforce_write_rate_limit(user.id)
    px = _require_finite(x, "x")
    py = _require_finite(y, "y")
    cx, cy = clamp_card_position(px, py, estimate_card_height(card.content_text))
    now = utcnow()
    card.x = cx
    card.y = cy
    card.updated_at = now
    await db.commit()
    await db.refresh(card)
    updated_at = await _touch_meta(now)
    liked = (
        await db.scalar(
            select(Like.card_id).where(Like.card_id == card_id, Like.user_id == user.id)
        )
        is not None
    )
    logger.info(
        "card_moved",
        extra={"event": "card_moved", "cardId": card_id, "actorId": user.id, "x": cx, "y": cy},
    )
    meta = await _meta_after_write(db, updated_at)
    return (
        serialize_card(card, user, await _like_count(db, card_id), liked),
        meta,
    )


async def toggle_like(db: AsyncSession, user: User, card_id: str) -> tuple[dict, dict]:
    card = await _lock_card(db, card_id)
    if card.author_id == user.id:
        logger.warning(
            "like_self_forbidden",
            extra={"event": "like_self_forbidden", "cardId": card_id, "actorId": user.id},
        )
        raise AppError(403, "FORBIDDEN", "不能给自己点赞")
    await enforce_write_rate_limit(user.id)

    existing = await db.scalar(
        select(Like).where(Like.card_id == card_id, Like.user_id == user.id)
    )
    now = utcnow()
    if existing is None:
        db.add(Like(card_id=card_id, user_id=user.id, created_at=now))
        liked = True
    else:
        await db.delete(existing)
        liked = False
    await db.flush()
    count = await _like_count(db, card_id)
    await db.commit()
    updated_at = await _touch_meta(now)
    logger.info(
        "card_liked",
        extra={"event": "card_liked", "cardId": card_id, "actorId": user.id, "liked": liked},
    )
    meta = await _meta_after_write(db, updated_at)
    return {"cardId": card_id, "count": count, "liked": liked}, meta
