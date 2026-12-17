"""Integration tests that need MySQL + Redis.

Run inside the compose network:
    RUN_INTEGRATION=1 docker compose exec api pytest -q

Skipped by default so plain unit tests work without services.
"""
import os
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.db import AsyncSessionLocal
from app.main import app
from app.models import User

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_INTEGRATION") != "1",
    reason="set RUN_INTEGRATION=1 with MySQL and Redis available",
)


async def test_auth_register_login_logout_flow() -> None:
    username = "it_" + uuid.uuid4().hex[:10]
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        try:
            # register -> auto login
            resp = await client.post(
                "/api/auth/register", json={"username": username, "password": "secret123"}
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["user"]["username"] == username
            assert body["user"]["avatarType"] == "letter"
            assert "requestId" not in body
            assert "ww_session" in client.cookies

            me = await client.get("/api/auth/me")
            assert me.status_code == 200
            assert me.json()["user"]["username"] == username

            # duplicate username
            dup = await client.post(
                "/api/auth/register", json={"username": username, "password": "secret123"}
            )
            assert dup.status_code == 409
            assert dup.json()["code"] == "CONFLICT"

            # logout invalidates the session server-side
            out = await client.post("/api/auth/logout")
            assert out.status_code == 200
            assert (await client.get("/api/auth/me")).status_code == 401

            # wrong password -> unified message
            bad = await client.post(
                "/api/auth/login", json={"username": username, "password": "wrongpass"}
            )
            assert bad.status_code == 401
            assert bad.json()["message"] == "账号密码错误！"

            # correct password with remember=true
            ok = await client.post(
                "/api/auth/login",
                json={"username": username, "password": "secret123", "remember": True},
            )
            assert ok.status_code == 200
            assert (await client.get("/api/auth/me")).status_code == 200

            # invalid username / short password -> specific messages
            short_name = await client.post(
                "/api/auth/register", json={"username": "ab", "password": "secret123"}
            )
            assert short_name.status_code == 400
            assert "3–20" in short_name.json()["message"]

            short_pw = await client.post(
                "/api/auth/register",
                json={"username": username + "_2", "password": "123"},
            )
            assert short_pw.status_code == 400
            assert "6–30" in short_pw.json()["message"]
        finally:
            await client.post("/api/auth/logout")

    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.username == username))
        await db.commit()


async def test_profile_nickname_and_avatar_lifecycle() -> None:
    import base64
    import json

    from app.redis_client import redis_client
    from app.services import realtime

    tiny_png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )
    username = "itp_" + uuid.uuid4().hex[:8]
    presence_key = f"presence:conn:it-{uuid.uuid4().hex[:10]}"
    transport = ASGITransport(app=app)

    async with AsyncClient(transport=transport, base_url="http://testserver") as anon:
        assert (await anon.patch("/api/auth/profile", json={"nickname": "x"})).status_code == 401
        assert (
            await anon.post("/api/auth/avatar", files={"file": ("a.png", tiny_png, "image/png")})
        ).status_code == 401
        assert (await anon.delete("/api/auth/avatar")).status_code == 401

    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        try:
            reg = await client.post(
                "/api/auth/register",
                json={"username": username, "password": "secret123", "nickname": " 初始昵称 "},
            )
            assert reg.status_code == 201, reg.text
            user = reg.json()["user"]
            assert user["nickname"] == "初始昵称"
            uid = user["id"]

            # Simulate an open WebSocket connection's presence entry.
            await redis_client.set(
                presence_key,
                json.dumps(
                    {
                        "userId": uid,
                        "nickname": "初始昵称",
                        "avatar": {"type": "letter", "value": user["avatarValue"], "url": None},
                        "ts": 1.0,
                    },
                    ensure_ascii=False,
                ),
                ex=60,
            )

            # Nickname update (trimmed) is persisted and mirrored into presence.
            upd = await client.patch("/api/auth/profile", json={"nickname": "  新昵称  "})
            assert upd.status_code == 200, upd.text
            assert upd.json()["user"]["nickname"] == "新昵称"
            assert (await client.get("/api/auth/me")).json()["user"]["nickname"] == "新昵称"
            presence = json.loads(await redis_client.get(presence_key))
            assert presence["nickname"] == "新昵称"
            ttl = await redis_client.ttl(presence_key)
            assert 0 < ttl <= 60

            # Validation: too long / blank after trim.
            too_long = await client.patch("/api/auth/profile", json={"nickname": "a" * 21})
            assert too_long.status_code == 400
            assert "1–20" in too_long.json()["message"]
            blank = await client.patch("/api/auth/profile", json={"nickname": "   "})
            assert blank.status_code == 400

            # Non-image uploads are rejected by magic-byte sniffing (no SVG).
            svg = await client.post(
                "/api/auth/avatar", files={"file": ("a.svg", b"<svg xmlns='x'/>", "image/svg+xml")}
            )
            assert svg.status_code == 400
            assert svg.json()["code"] == "VALIDATION"
            fake_png = await client.post(
                "/api/auth/avatar", files={"file": ("a.png", b"not really a png", "image/png")}
            )
            assert fake_png.status_code == 400

            # Valid upload: URL is served through the static mount and presence updates.
            up = await client.post(
                "/api/auth/avatar", files={"file": ("avatar.png", tiny_png, "image/png")}
            )
            assert up.status_code == 200, up.text
            uploaded = up.json()["user"]
            assert uploaded["avatarType"] == "image"
            first_url = uploaded["avatarUrl"]
            assert first_url.startswith("/api/static/uploads/avatars/")
            assert first_url.endswith(".png")
            served = await client.get(first_url)
            assert served.status_code == 200
            assert served.content == tiny_png
            presence = json.loads(await redis_client.get(presence_key))
            assert presence["avatar"]["type"] == "image"
            assert presence["avatar"]["url"] == first_url

            # Replacing removes the previous upload; deleted URLs return 404.
            up2 = await client.post(
                "/api/auth/avatar", files={"file": ("avatar2.png", tiny_png, "image/png")}
            )
            assert up2.status_code == 200
            second_url = up2.json()["user"]["avatarUrl"]
            assert second_url != first_url
            assert (await client.get(first_url)).status_code == 404
            assert (await client.get(second_url)).status_code == 200

            # Reset to a letter avatar removes the file and updates presence.
            reset = await client.delete("/api/auth/avatar")
            assert reset.status_code == 200
            after = reset.json()["user"]
            assert after["avatarType"] == "letter"
            assert after["avatarUrl"] is None
            assert after["avatarValue"] == str(uid % 6)
            assert (await client.get(second_url)).status_code == 404
            presence = json.loads(await redis_client.get(presence_key))
            assert presence["avatar"]["type"] == "letter"
            assert presence["avatar"]["url"] is None
            # Event type is part of the documented realtime protocol.
            assert realtime.EVENTS_CHANNEL
        finally:
            await redis_client.delete(presence_key)
            await client.post("/api/auth/logout")

    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.username == username))
        await db.commit()


async def test_avatar_upload_size_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import settings

    monkeypatch.setattr(settings, "avatar_max_bytes", 64)
    username = "its_" + uuid.uuid4().hex[:8]
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        try:
            reg = await client.post(
                "/api/auth/register", json={"username": username, "password": "secret123"}
            )
            assert reg.status_code == 201
            big = b"\x89PNG\r\n\x1a\n" + b"0" * 100
            resp = await client.post(
                "/api/auth/avatar", files={"file": ("big.png", big, "image/png")}
            )
            assert resp.status_code == 413
            assert resp.json()["code"] == "FILE_TOO_LARGE"
            assert (await client.get("/api/auth/me")).json()["user"]["avatarType"] == "letter"
        finally:
            await client.post("/api/auth/logout")

    async with AsyncSessionLocal() as db:
        await db.execute(delete(User).where(User.username == username))
        await db.commit()
