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
