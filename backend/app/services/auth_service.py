import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app import security
from app.config import settings
from app.errors import AppError
from app.models import User
from app.redis_client import redis_client

USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fff]{3,20}$")
LETTER_AVATAR_COUNT = 6


def validate_username(username: str) -> str:
    value = username.strip()
    if not USERNAME_RE.fullmatch(value):
        raise AppError(400, "VALIDATION", "账号需为 3–20 位字母、数字、下划线或中文")
    return value


def validate_password(password: str) -> str:
    if not isinstance(password, str) or not (6 <= len(password) <= 30):
        raise AppError(400, "VALIDATION", "密码长度需为 6–30 位")
    return password


def validate_nickname(nickname: str | None, fallback: str) -> str:
    if nickname is None:
        return fallback
    value = nickname.strip()
    if not (1 <= len(value) <= 20):
        raise AppError(400, "VALIDATION", "昵称长度需为 1–20 位")
    return value


async def register_user(
    db: AsyncSession, username: str, password: str, nickname: str | None = None
) -> User:
    username = validate_username(username)
    password = validate_password(password)
    display_name = validate_nickname(nickname, username)

    existing = await db.scalar(select(User.id).where(User.username == username))
    if existing is not None:
        raise AppError(409, "CONFLICT", "该账号已被注册")

    user = User(
        username=username,
        nickname=display_name,
        password_hash=security.hash_password(password),
        avatar_type="letter",
        avatar_value="0",
        is_demo=False,
    )
    db.add(user)
    await db.flush()
    user.avatar_value = str(user.id % LETTER_AVATAR_COUNT)
    await db.commit()
    await db.refresh(user)
    return user


async def authenticate_user(db: AsyncSession, username: str, password: str) -> User | None:
    user = await db.scalar(select(User).where(User.username == username.strip()))
    if user is None or not security.verify_password(password, user.password_hash):
        return None
    return user


async def create_session(user_id: int, remember: bool) -> tuple[str, int]:
    ttl = settings.session_ttl_remember if remember else settings.session_ttl_default
    token = security.new_session_token()
    await redis_client.set(security.session_key(token), str(user_id), ex=ttl)
    return token, ttl


async def get_session_user_id(token: str) -> int | None:
    raw = await redis_client.get(security.session_key(token))
    if raw is None:
        return None
    try:
        return int(raw)
    except ValueError:
        return None


async def destroy_session(token: str) -> None:
    await redis_client.delete(security.session_key(token))


def _login_rl_key(ip: str, username: str) -> str:
    return f"rl:login:{ip}:{username}"


async def check_login_rate_limit(ip: str, username: str) -> None:
    raw = await redis_client.get(_login_rl_key(ip, username))
    if raw is not None and int(raw) >= settings.login_rate_limit:
        raise AppError(429, "RATE_LIMITED", "尝试次数过多，请稍后再试")


async def record_login_failure(ip: str, username: str) -> None:
    key = _login_rl_key(ip, username)
    pipe = redis_client.pipeline()
    pipe.incr(key)
    pipe.expire(key, settings.login_rate_window)
    await pipe.execute()


async def clear_login_failures(ip: str, username: str) -> None:
    await redis_client.delete(_login_rl_key(ip, username))


def serialize_user(user: User) -> dict:
    avatar_url = (
        f"/api/static/avatars/{user.avatar_value}.png" if user.avatar_type == "image" else None
    )
    return {
        "id": user.id,
        "username": user.username,
        "nickname": user.nickname,
        "avatarType": user.avatar_type,
        "avatarValue": user.avatar_value,
        "avatarUrl": avatar_url,
        "isDemo": user.is_demo,
    }
