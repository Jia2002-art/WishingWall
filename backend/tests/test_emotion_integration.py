"""Integration tests for emotion scoring on the write path (AC-21/AC-22).

Run with:
    RUN_INTEGRATION=1 docker compose exec api pytest -q
"""
import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.db import AsyncSessionLocal
from app.main import app
from app.models import Card, Like, User
from app.redis_client import redis_client
from app.seed import SEED_CARDS, seed_card_id

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1 with MySQL and Redis available",
)


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")


async def _register(client: AsyncClient) -> dict:
    username = f"ite_{uuid.uuid4().hex[:8]}"
    resp = await client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["user"]


async def _cleanup(usernames: list[str]) -> None:
    async with AsyncSessionLocal() as db:
        user_rows = (await db.scalars(select(User).where(User.username.in_(usernames)))).all()
        user_ids = [u.id for u in user_rows]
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
    await redis_client.delete("wall:updated_at")


async def test_seed_cards_carry_curated_emotion_and_fixed_score() -> None:
    async with _client() as client:
        snap = await client.get("/api/cards")
        assert snap.status_code == 200
        cards = {card["id"]: card for card in snap.json()["cards"]}
        for index, spec in enumerate(SEED_CARDS, start=1):
            card = cards[seed_card_id(index)]
            assert card["emotion"] == spec["emotion"]
            # Demo cards keep human-curated labels; the stored score keeps the
            # label's sign and magnitude (fresh seeds store a fixed ±1/0
            # placeholder, pre-existing rows may still hold older engine scores).
            score = card["emotionScore"]
            assert isinstance(score, (int, float))
            if spec["emotion"] == "neutral":
                assert abs(score) <= 0.5, (card["id"], score)
            else:
                assert abs(score) > 0.5, (card["id"], score)
                assert (score > 0) == (spec["emotion"] == "positive"), (card["id"], score)


async def test_create_and_edit_recompute_emotion() -> None:
    async with _client() as client:
        user = await _register(client)
        try:
            resp = await client.post(
                "/api/cards",
                json={
                    "contentHtml": "非常感谢公司的<b>贴心安排</b>，这个功能真的很好用！",
                    "x": 900,
                    "y": 400,
                },
            )
            assert resp.status_code == 201, resp.text
            card = resp.json()["card"]
            assert card["emotion"] == "positive"
            # Model score is P(positive) - P(negative): sign follows the label.
            assert card["emotionScore"] > 0

            # Edit flips the emotion and updates the score in the same write.
            resp = await client.patch(
                f"/api/cards/{card['id']}",
                json={"contentHtml": "流程太繁琐了，体验非常糟糕"},
            )
            assert resp.status_code == 200, resp.text
            edited = resp.json()["card"]
            assert edited["emotion"] == "negative"
            assert edited["emotionScore"] < 0

            # Neutral content ends up neutral with a score close to zero.
            resp = await client.patch(
                f"/api/cards/{card['id']}",
                json={"contentHtml": "会议室在五楼，茶水间在三楼"},
            )
            neutral = resp.json()["card"]
            assert neutral["emotion"] == "neutral"
            assert abs(neutral["emotionScore"]) <= 0.5

            # Reading through the snapshot returns the stored label + score.
            snap = await client.get("/api/cards")
            found = next(c for c in snap.json()["cards"] if c["id"] == card["id"])
            assert found["emotion"] == "neutral"
            assert found["emotionScore"] == neutral["emotionScore"]
        finally:
            await _cleanup([user["username"]])
