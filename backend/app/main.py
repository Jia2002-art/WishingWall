import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import auth, cards, health
from app.config import settings
from app.db import engine
from app.errors import AppError
from app.logging_setup import configure_logging
from app.redis_client import redis_client
from app.ws import router as ws_router
from app.ws.hub import hub

configure_logging()
logger = logging.getLogger("app.request")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("app_starting", extra={"event": "startup", "env": settings.app_env})
    await hub.start()
    try:
        yield
    finally:
        await hub.stop()
        await redis_client.aclose()
        await engine.dispose()
        logger.info("app_stopped", extra={"event": "shutdown"})


app = FastAPI(
    title="WishingWall API",
    version="0.1.0",
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

_static_dir = Path(__file__).resolve().parent / "static"
_static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/api/static", StaticFiles(directory=_static_dir), name="static")


@app.middleware("http")
async def request_logging(request: Request, call_next):
    request_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        response.headers["X-Request-Id"] = request_id
        # API responses carry personalized state (likedCardIds, session) and must
        # never be stored by browser or intermediary caches.
        if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response
    except Exception:
        logger.exception(
            "request_failed",
            extra={"event": "http_request_error", "requestId": request_id, "path": request.url.path},
        )
        raise
    finally:
        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        if request.url.path != "/api/health":
            extra = {
                "event": "http_request",
                "requestId": request_id,
                "method": request.method,
                "path": request.url.path,
                "status": status_code,
                "durationMs": duration_ms,
                "clientIp": request.headers.get("x-real-ip")
                or (request.client.host if request.client else None),
            }
            if duration_ms > 200:
                logger.warning("slow_request", extra=extra)
            else:
                logger.info("http_request", extra=extra)


@app.exception_handler(AppError)
async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"code": exc.code, "message": exc.message})


@app.exception_handler(RequestValidationError)
async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    logger.info(
        "validation_error",
        extra={"event": "validation_error", "path": request.url.path, "errors": exc.errors()[:5]},
    )
    return JSONResponse(status_code=422, content={"code": "VALIDATION", "message": "参数不合法"})


@app.exception_handler(StarletteHTTPException)
async def handle_http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = {404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
    message = {404: "资源不存在", 405: "方法不允许"}.get(exc.status_code, str(exc.detail))
    return JSONResponse(status_code=exc.status_code, content={"code": code, "message": message})


@app.exception_handler(Exception)
async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "unhandled_exception",
        extra={"event": "unhandled_exception", "path": request.url.path},
    )
    return JSONResponse(status_code=500, content={"code": "INTERNAL", "message": "服务异常，请稍后重试"})


app.include_router(health.router, prefix="/api", tags=["health"])
app.include_router(auth.router, prefix="/api", tags=["auth"])
app.include_router(cards.router, prefix="/api", tags=["cards"])
app.include_router(ws_router.router, tags=["realtime"])
