"""Integration tests for the card REST API (requires MySQL + Redis).

Run inside the compose network:
    RUN_INTEGRATION=1 docker compose exec api pytest -q
"""
import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.config import settings
from app.db import AsyncSessionLocal
from app.main import app
from app.models import Card, Like, User
from app.redis_client import redis_client
from app.services.card_rules import clamp_card_position, estimate_card_height

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1 with MySQL and Redis available",
)


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")


async def _register(client: AsyncClient, prefix: str = "itc") -> dict:
    username = f"{prefix}_{uuid.uuid4().hex[:8]}"
    resp = await client.post(
        "/api/auth/register", json={"username": username, "password": "secret123"}
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["user"]


async def _cleanup(usernames: list[str], card_ids: list[str]) -> None:
    async with AsyncSessionLocal() as db:
        user_rows = (await db.scalars(select(User).where(User.username.in_(usernames)))).all()
        user_ids = [u.id for u in user_rows]
        if card_ids:
            await db.execute(delete(Like).where(Like.card_id.in_(card_ids)))
            await db.execute(delete(Card).where(Card.id.in_(card_ids)))
        if user_ids:
            await db.execute(delete(Like).where(Like.user_id.in_(user_ids)))
            await db.execute(delete(User).where(User.id.in_(user_ids)))
        await db.commit()
    for uid in user_ids:
        await redis_client.delete(f"rl:write:{uid}")
    # Let meta.updatedAt fall back to the latest DB row again.
    await redis_client.delete("wall:updated_at")


async def test_anonymous_can_read_but_not_write() -> None:
    async with _client() as client:
        snap = await client.get("/api/cards")
        assert snap.status_code == 200
        assert snap.headers.get("cache-control") == "no-store"
        assert snap.headers.get("x-request-id")
        body = snap.json()
        assert body["total"] >= 10
        assert len(body["cards"]) == body["total"]
        assert body["likedCardIds"] == []
        first = body["cards"][0]
        assert {"id", "author", "contentHtml", "x", "y", "rotation", "emotion", "likeCount",
                "createdAt", "updatedAt"} <= set(first)
        assert "password" not in str(first["author"]).lower()

        created = await client.post(
            "/api/cards", json={"contentHtml": "游客不能发", "x": 500, "y": 500}
        )
        assert created.status_code == 401
        assert created.json()["code"] == "UNAUTHENTICATED"
        assert (await client.patch("/api/cards/seed-card-01", json={"contentHtml": "x"})).status_code == 401
        assert (await client.post("/api/cards/seed-card-01/move", json={"x": 1, "y": 1})).status_code == 401
        assert (await client.post("/api/cards/seed-card-01/like")).status_code == 401
        assert (await client.get("/api/cards/no-such-card")).status_code == 404


async def test_card_create_update_move_like_permissions() -> None:
    usernames: list[str] = []
    card_ids: list[str] = []
    async with _client() as client_a, _client() as client_b:
        user_a = await _register(client_a, "ita")
        user_b = await _register(client_b, "itb")
        usernames = [user_a["username"], user_b["username"]]

        # --- create: sanitizes, clamps, derives rotation
        resp = await client_a.post(
            "/api/cards",
            json={"contentHtml": "<b>会议室在五楼</b><script>alert(1)</script>", "x": 0, "y": 0},
        )
        assert resp.status_code == 201, resp.text
        created = resp.json()
        card = created["card"]
        card_ids.append(card["id"])
        assert card["contentHtml"] == "<b>会议室在五楼</b>"
        assert card["contentText"] == "会议室在五楼"
        assert card["author"]["id"] == user_a["id"]
        assert card["likeCount"] == 0 and card["likedByMe"] is False
        expected_x, expected_y = clamp_card_position(0, 0, estimate_card_height("会议室在五楼"))
        assert card["x"] == expected_x == 234.0 and card["y"] == expected_y
        assert card["y"] >= estimate_card_height("会议室在五楼") / 2  # clamped inside canvas
        assert -4.0 <= card["rotation"] <= 4.0
        assert card["emotion"] == "neutral"
        assert created["meta"]["total"] >= 11
        assert created["meta"]["updatedAt"].endswith("Z")

        # --- validation
        empty = await client_a.post("/api/cards", json={"contentHtml": "<b> </b><br>", "x": 500, "y": 500})
        assert empty.status_code == 400
        assert "不能为空" in empty.json()["message"]
        too_long = await client_a.post(
            "/api/cards", json={"contentHtml": "字" * 501, "x": 500, "y": 500}
        )
        assert too_long.status_code == 400
        assert "500" in too_long.json()["message"]
        just_right = await client_a.post(
            "/api/cards", json={"contentHtml": "字" * 500, "x": 500, "y": 500}
        )
        assert just_right.status_code == 201
        card_ids.append(just_right.json()["card"]["id"])
        bad_coords = await client_a.post(
            "/api/cards",
            content=b'{"contentHtml": "ok", "x": NaN, "y": 500}',
            headers={"content-type": "application/json"},
        )
        assert bad_coords.status_code == 400
        assert bad_coords.json()["code"] == "VALIDATION"

        # --- read by anyone (anonymous)
        async with _client() as anon:
            detail = await anon.get(f"/api/cards/{card['id']}")
            assert detail.status_code == 200
            assert detail.json()["card"]["contentText"] == "会议室在五楼"
        missing = await client_a.get("/api/cards/does-not-exist")
        assert missing.status_code == 404

        # --- update: author only
        forbid = await client_b.patch(
            f"/api/cards/{card['id']}", json={"contentHtml": "篡改"}
        )
        assert forbid.status_code == 403
        assert forbid.json()["code"] == "FORBIDDEN"

        upd = await client_a.patch(
            f"/api/cards/{card['id']}", json={"contentHtml": "<i>修改</i><b>后</b>"}
        )
        assert upd.status_code == 200
        assert upd.json()["card"]["contentHtml"] == "<i>修改</i><b>后</b>"
        assert upd.json()["card"]["contentText"] == "修改后"
        assert upd.json()["card"]["createdAt"] == card["createdAt"]

        # --- move: author only, clamped
        move_forbid = await client_b.post(
            f"/api/cards/{card['id']}/move", json={"x": 400, "y": 400}
        )
        assert move_forbid.status_code == 403

        moved = await client_a.post(
            f"/api/cards/{card['id']}/move", json={"x": 9999, "y": 9999}
        )
        assert moved.status_code == 200
        moved_card = moved.json()["card"]
        assert moved_card["x"] == 1670.0
        assert moved_card["y"] <= 1010.0 - 50.0
        assert moved_card["y"] > 700.0

        # --- like: not on own card, toggle, per-user state in snapshot
        self_like = await client_a.post(f"/api/cards/{card['id']}/like")
        assert self_like.status_code == 403
        assert self_like.json()["message"] == "不能给自己点赞"

        like = await client_b.post(f"/api/cards/{card['id']}/like")
        assert like.status_code == 200
        assert like.json()["liked"] is True
        assert like.json()["count"] == 1
        assert like.json()["cardId"] == card["id"]

        snap_b = (await client_b.get("/api/cards")).json()
        snap_a = (await client_a.get("/api/cards")).json()
        assert card["id"] in snap_b["likedCardIds"]
        assert card["id"] not in snap_a["likedCardIds"]
        found = next(c for c in snap_b["cards"] if c["id"] == card["id"])
        assert found["likeCount"] == 1

        unlike = await client_b.post(f"/api/cards/{card['id']}/like")
        assert unlike.status_code == 200
        assert unlike.json()["liked"] is False
        assert unlike.json()["count"] == 0

        like_missing = await client_b.post("/api/cards/no-such-card/like")
        assert like_missing.status_code == 404

    await _cleanup(usernames, card_ids)


async def test_write_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "write_rate_limit", 3)
    usernames: list[str] = []
    card_ids: list[str] = []
    try:
        async with _client() as client:
            user = await _register(client, "itrl")
            usernames.append(user["username"])
            statuses = []
            for i in range(4):
                resp = await client.post(
                    "/api/cards", json={"contentHtml": f"限流测试 {i}", "x": 400, "y": 400}
                )
                statuses.append(resp.status_code)
                if resp.status_code == 201:
                    card_ids.append(resp.json()["card"]["id"])
            assert statuses == [201, 201, 201, 429]
            last = await client.post(
                "/api/cards", json={"contentHtml": "超限", "x": 400, "y": 400}
            )
            assert last.json()["code"] == "RATE_LIMITED"
    finally:
        await _cleanup(usernames, card_ids)
