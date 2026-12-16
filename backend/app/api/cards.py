from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_optional_user, require_user
from app.db import get_db
from app.models import User
from app.schemas.card import CreateCardRequest, MoveCardRequest, UpdateCardRequest
from app.services import card_service

router = APIRouter()


@router.get("/cards")
async def list_cards(
    user: User | None = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Full snapshot (M2 REST read path; M3 keeps this as a fallback for the WS snapshot)."""
    return await card_service.snapshot(db, user)


@router.get("/cards/{card_id}")
async def get_card(
    card_id: str,
    user: User | None = Depends(get_optional_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return {"card": await card_service.get_card(db, card_id, user)}


@router.post("/cards", status_code=201)
async def create_card(
    payload: CreateCardRequest,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    card, meta = await card_service.create_card(db, user, payload.x, payload.y, payload.contentHtml)
    return {"card": card, "meta": meta}


@router.patch("/cards/{card_id}")
async def update_card(
    card_id: str,
    payload: UpdateCardRequest,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    card, meta = await card_service.update_card(db, user, card_id, payload.contentHtml)
    return {"card": card, "meta": meta}


@router.post("/cards/{card_id}/move")
async def move_card(
    card_id: str,
    payload: MoveCardRequest,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    card, meta = await card_service.move_card(db, user, card_id, payload.x, payload.y)
    return {"card": card, "meta": meta}


@router.post("/cards/{card_id}/like")
async def toggle_like(
    card_id: str,
    user: User = Depends(require_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    result, meta = await card_service.toggle_like(db, user, card_id)
    return {**result, "meta": meta}
