"""Container bootstrap: wait for deps, then run migrations + seed under a MySQL advisory lock.

With `--scale api=2`, both instances call this at the same time. The GET_LOCK
guard serializes them so migrations and seed run exactly once per start.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time

import pymysql
import redis as sync_redis
from alembic import command
from alembic.config import Config

from app.config import settings
from app.logging_setup import configure_logging

logger = logging.getLogger("app.bootstrap")

LOCK_NAME = "wishingwall_bootstrap"


def wait_for_mysql(timeout: int = 120) -> None:
    deadline = time.monotonic() + timeout
    while True:
        try:
            conn = pymysql.connect(
                host=settings.mysql_host,
                port=settings.mysql_port,
                user=settings.mysql_user,
                password=settings.mysql_password,
                database=settings.mysql_db,
                charset="utf8mb4",
                connect_timeout=3,
            )
            conn.close()
            return
        except Exception as exc:  # noqa: BLE001
            if time.monotonic() > deadline:
                raise RuntimeError("MySQL not reachable in time") from exc
            logger.info("waiting_for_mysql", extra={"event": "wait_mysql"})
            time.sleep(2)


def wait_for_redis(timeout: int = 60) -> None:
    deadline = time.monotonic() + timeout
    client = sync_redis.Redis(host=settings.redis_host, port=settings.redis_port, db=settings.redis_db)
    while True:
        try:
            client.ping()
            client.close()
            return
        except Exception as exc:  # noqa: BLE001
            if time.monotonic() > deadline:
                raise RuntimeError("Redis not reachable in time") from exc
            logger.info("waiting_for_redis", extra={"event": "wait_redis"})
            time.sleep(2)


def _acquire_lock(conn: pymysql.connections.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute("SELECT GET_LOCK(%s, %s)", (LOCK_NAME, 60))
        row = cur.fetchone()
    if not row or row[0] != 1:
        raise RuntimeError("failed to acquire bootstrap lock")


def _release_lock(conn: pymysql.connections.Connection) -> None:
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT RELEASE_LOCK(%s)", (LOCK_NAME,))
    finally:
        conn.close()


def main() -> None:
    configure_logging()
    wait_for_mysql()
    wait_for_redis()

    lock_conn = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        database=settings.mysql_db,
        charset="utf8mb4",
        autocommit=True,
    )
    _acquire_lock(lock_conn)
    try:
        alembic_ini = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "alembic.ini")
        command.upgrade(Config(alembic_ini), "head")

        from app.db import engine
        from app.redis_client import redis_client
        from app.seed import run_seed

        # Alembic's fileConfig resets logging; restore our JSON logging for seed output.
        configure_logging()

        async def _seed_and_close() -> dict[str, int]:
            try:
                return await run_seed(reset=False)
            finally:
                await redis_client.aclose()
                await engine.dispose()

        summary = asyncio.run(_seed_and_close())
        logger.info("bootstrap_done", extra={"event": "bootstrap_done", **summary})
    finally:
        _release_lock(lock_conn)


if __name__ == "__main__":
    main()
