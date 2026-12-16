from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_db
from app.errors import AppError
from app.models import User
from app.services import auth_service


async def get_optional_user(
    request: Request, db: AsyncSession = Depends(get_db)
) -> User | None:
    token = request.cookies.get(settings.cookie_name)
    if not token:
        return None
    user_id = await auth_service.get_session_user_id(token)
    if user_id is None:
        return None
    return await db.get(User, user_id)


async def require_user(user: User | None = Depends(get_optional_user)) -> User:
    if user is None:
        raise AppError(401, "UNAUTHENTICATED", "请先登录")
    return user
