"""Shared test fixtures.

pytest-asyncio creates a fresh event loop per test, but the SQLAlchemy async
engine and the redis client keep pooled connections bound to the loop that
created them.  Disposing both after every test avoids
"Future attached to a different loop" errors across tests.

The same teardown also removes any rows left behind by failed integration
tests (all test accounts are created with an ``it`` prefix) so the demo wall
stays clean even when an assertion fails mid-test.
"""
import pytest
from sqlalchemy import delete, select

from app.db import AsyncSessionLocal, engine
from app.models import Card, Like, User
from app.redis_client import redis_client
from app.services import avatar_service


@pytest.fixture(autouse=True)
async def _test_isolation():
    yield
    try:
        async with AsyncSessionLocal() as db:
            user_rows = (
                await db.execute(
                    select(User.id, User.avatar_type, User.avatar_value).where(
                        User.username.like("it%")
                    )
                )
            ).all()
            user_ids = [row[0] for row in user_rows]
            if user_ids:
                card_ids = list(
                    (await db.scalars(select(Card.id).where(Card.author_id.in_(user_ids)))).all()
                )
                if card_ids:
                    await db.execute(delete(Like).where(Like.card_id.in_(card_ids)))
                    await db.execute(delete(Card).where(Card.id.in_(card_ids)))
                await db.execute(delete(Like).where(Like.user_id.in_(user_ids)))
                await db.execute(delete(User).where(User.id.in_(user_ids)))
                await db.commit()
                for uid in user_ids:
                    await redis_client.delete(f"rl:write:{uid}")
                for _, avatar_type, avatar_value in user_rows:
                    if avatar_type == "image":
                        avatar_service.delete_uploaded_avatar(avatar_value)
            # Let meta.updatedAt fall back to the latest DB row again.
            await redis_client.delete("wall:updated_at")
    finally:
        await engine.dispose()
        await redis_client.aclose()
