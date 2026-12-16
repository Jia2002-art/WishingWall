from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_optional_user
from app.config import settings
from app.db import get_db
from app.errors import AppError
from app.models import User
from app.redis_client import redis_client
from app.schemas.auth import LoginRequest, RegisterRequest
from app.services import auth_service

router = APIRouter()


def _client_ip(request: Request) -> str:
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else "unknown"


def _set_session_cookie(response: Response, token: str, remember: bool) -> None:
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.session_ttl_remember if remember else None,
        path="/",
    )


@router.post("/auth/register", status_code=201)
async def register(
    payload: RegisterRequest, response: Response, db: AsyncSession = Depends(get_db)
) -> dict:
    user = await auth_service.register_user(db, payload.username, payload.password, payload.nickname)
    token, _ = await auth_service.create_session(user.id, remember=False)
    _set_session_cookie(response, token, remember=False)
    return {"user": auth_service.serialize_user(user)}


@router.post("/auth/login")
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict:
    ip = _client_ip(request)
    username = payload.username.strip()
    await auth_service.check_login_rate_limit(ip, username)

    user = await auth_service.authenticate_user(db, username, payload.password)
    if user is None:
        await auth_service.record_login_failure(ip, username)
        raise AppError(401, "UNAUTHENTICATED", "账号密码错误！")

    await auth_service.clear_login_failures(ip, username)
    token, _ = await auth_service.create_session(user.id, remember=payload.remember)
    _set_session_cookie(response, token, remember=payload.remember)
    return {"user": auth_service.serialize_user(user)}


@router.post("/auth/logout")
async def logout(request: Request, response: Response) -> dict:
    token = request.cookies.get(settings.cookie_name)
    if token:
        await auth_service.destroy_session(token)
    response.delete_cookie(settings.cookie_name, path="/")
    return {"ok": True}


@router.get("/auth/me")
async def me(user: User | None = Depends(get_optional_user)) -> dict:
    if user is None:
        raise AppError(401, "UNAUTHENTICATED", "请先登录")
    return {"user": auth_service.serialize_user(user)}
