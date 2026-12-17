from fastapi import APIRouter, Depends, File, Request, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_optional_user, require_user
from app.config import settings
from app.db import get_db
from app.errors import AppError
from app.models import User
from app.redis_client import redis_client
from app.schemas.auth import LoginRequest, ProfileUpdateRequest, RegisterRequest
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


@router.patch("/auth/profile")
async def update_profile(
    payload: ProfileUpdateRequest,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    previous = user.nickname
    user = await auth_service.update_nickname(db, user, payload.nickname)
    if user.nickname != previous:
        await auth_service.broadcast_profile_update(user)
    return {"user": auth_service.serialize_user(user)}


@router.post("/auth/avatar")
async def upload_avatar(
    file: UploadFile = File(...),
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    # Read one byte past the cap so oversized uploads fail without buffering it all.
    data = await file.read(settings.avatar_max_bytes + 1)
    await file.close()
    user = await auth_service.update_avatar(db, user, data)
    await auth_service.broadcast_profile_update(user)
    return {"user": auth_service.serialize_user(user)}


@router.delete("/auth/avatar")
async def remove_avatar(
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    had_image = user.avatar_type == "image"
    user = await auth_service.reset_avatar(db, user)
    if had_image:
        await auth_service.broadcast_profile_update(user)
    return {"user": auth_service.serialize_user(user)}
