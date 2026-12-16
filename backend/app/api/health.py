import socket
from datetime import datetime, timezone
from time import perf_counter

from fastapi import APIRouter, Response
from sqlalchemy import text

from app.config import settings
from app.db import engine
from app.redis_client import redis_client

router = APIRouter()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


@router.get("/health")
async def health(response: Response) -> dict:
    deps: dict[str, dict] = {}
    healthy = True

    start = perf_counter()
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        deps["mysql"] = {"ok": True, "latencyMs": round((perf_counter() - start) * 1000, 2)}
    except Exception as exc:  # noqa: BLE001
        healthy = False
        deps["mysql"] = {"ok": False, "error": type(exc).__name__}

    start = perf_counter()
    try:
        await redis_client.ping()
        info = await redis_client.info("server")
        deps["redis"] = {
            "ok": True,
            "latencyMs": round((perf_counter() - start) * 1000, 2),
            "version": info.get("redis_version"),
        }
    except Exception as exc:  # noqa: BLE001
        healthy = False
        deps["redis"] = {"ok": False, "error": type(exc).__name__}

    if not healthy:
        response.status_code = 503

    return {
        "status": "ok" if healthy else "degraded",
        "service": settings.app_name,
        "instance": socket.gethostname(),
        "time": _now_iso(),
        "deps": deps,
    }
