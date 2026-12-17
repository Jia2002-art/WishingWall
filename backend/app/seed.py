"""Idempotent demo seed: 8 demo accounts + 10 sample cards.

Run inside the api container:
    python -m app.seed            # create only what is missing
    python -m app.seed --reset    # wipe all business data, then re-seed

Notes
-----
- Seed card ids are stable ("seed-card-01" ...) so re-running is idempotent.
- 8 of the 10 cards come from the Figma prototype (positions converted to the
  logical canvas center anchor). The prototype shows at most 8 online users, so
  the design's "10 likes" are capped at 7 (all other demo accounts).
- `emotion` values below are curated labels matching the prototype's three
  columns; the rule engine introduced in M4 will re-derive scores and tests will
  assert these labels stay consistent.
- SEED_TIME is stored as naive UTC: 2026-04-20 07:23:32Z == 15:23:32 UTC+8,
  the timestamp shown in the prototype.
"""
from __future__ import annotations

import argparse
import asyncio
import html
import logging
from datetime import datetime

from sqlalchemy import delete, select

from app.db import AsyncSessionLocal, engine
from app.emotion import classify_text
from app.logging_setup import configure_logging
from app.models import Card, Like, User
from app.redis_client import redis_client
from app.security import hash_password
from app.services import avatar_service
from app.services.card_rules import rotation_for

logger = logging.getLogger("app.seed")

DEMO_PASSWORD = "demo123456"
SEED_TIME = datetime(2026, 4, 20, 7, 23, 32)

# Avatar images are pre-resized copies of the PNGs embedded in prototype.fig
# (hashes match the imageHash values in the Figma file).
DEMO_USERS = [
    {"username": "zhaoxin", "nickname": "赵欣", "avatar_type": "image",
     "avatar_value": "34b5102dc42c453877663fbe21d59ba0b9ff5101"},
    {"username": "cuixiaolin", "nickname": "崔晓琳", "avatar_type": "image",
     "avatar_value": "8b307dd7594923db63d873694c2a7dd623a8ed64"},
    {"username": "wuchangshuo", "nickname": "吴昌硕", "avatar_type": "image",
     "avatar_value": "edf94fbef1ec72d5085f14d3e7fac000681d6109"},
    {"username": "dongqichang", "nickname": "董其昌", "avatar_type": "image",
     "avatar_value": "20e9fb212e12564b50e5a5e104689cca71a5ff80"},
    {"username": "wangmeili", "nickname": "王美丽", "avatar_type": "image",
     "avatar_value": "aa2252b1c7f519df8183fd366729d4f1c8c5023d"},
    {"username": "liu", "nickname": "刘", "avatar_type": "letter", "avatar_value": "0"},
    {"username": "z_demo", "nickname": "Z", "avatar_type": "letter", "avatar_value": "1"},
    {"username": "c_demo", "nickname": "C", "avatar_type": "letter", "avatar_value": "2"},
]

SEED_CARDS = [
    {
        "author": "zhaoxin",
        "text": "点赞这次新上行的财务审批系统！ 以前报销流程简直是职场黑洞，现在手机上一键提交，进度透明化，平均打款时间缩短了一半。这种能实实在在减少无效内耗的工具升级，建议全公司推广。",
        "x": 514.0, "y": 315.0, "emotion": "positive", "likes": 5,
    },
    {
        "author": "wangmeili",
        "text": "部门最近出现了很严重的表演性加班风气。领导不走没人敢走，哪怕手头工作已经做完了。这种靠时长来衡量产出的逻辑很过时，不仅消耗了大家的耐心，更降低了白天的核心效率。",
        "x": 775.0, "y": 405.0, "emotion": "negative", "likes": 1,
    },
    {
        "author": "wuchangshuo",
        "text": "目前业务侧和技术侧的沟通成本极高。每次遇到边界模糊的问题，第一反应不是如何解决，而是先自证清白。如果KPI里不加入协作维度的考评，项目推进只会越来越慢。",
        "x": 1102.0, "y": 317.0, "emotion": "negative", "likes": 7,
    },
    {
        "author": "zhaoxin",
        "text": "感谢公司在休息区增设的静音舱。这对我们这种需要深度思考的岗位太有用了。当开放式办公区太吵时，能有一个独立的小空间临时打个电话或赶个方案，极大地提升了幸福感。",
        "x": 1381.0, "y": 415.0, "emotion": "positive", "likes": 2,
    },
    {
        "author": "wuchangshuo",
        "text": "最近公司规模扩大，工位排布变得非常紧密。虽然理解空间压力，但希望能优化一下通风系统，目前下午时段二氧化碳浓度体感偏高，容易导致员工犯困。",
        "x": 442.0, "y": 598.0, "emotion": "neutral", "likes": 7,
    },
    {
        "author": "cuixiaolin",
        "text": "领导层能直面员工关于业务缩减的质疑，这种坦诚的态度在这个阶段非常重要。知道了公司的难处和未来的具体策略，大家干起活来也更有底气。",
        "x": 763.0, "y": 600.0, "emotion": "positive", "likes": 0,
    },
    {
        "author": "dongqichang",
        "text": "很多老员工发现，新入职同事的倒挂现象比较明显。如果公司没有一套明确的调薪机制来对标市场水平，很难留住核心骨干，建议HR能给出一份更具说服力的职级薪酬矩阵。",
        "x": 1026.0, "y": 649.0, "emotion": "negative", "likes": 0,
    },
    {
        "author": "wuchangshuo",
        "text": "现在的内训频率很高，这点体现了公司对员工成长的重视。但课程内容有些过于理论化，建议多邀请一线实战派同事分享案例，减少一些大话、套话。",
        "x": 1348.0, "y": 560.0, "emotion": "neutral", "likes": 7,
    },
    # Two extra samples so the seed has 10 cards (D7); the prototype contains 8.
    {
        "author": "liu",
        "text": "食堂最近的轻食窗口是个不错的尝试，口味也还可以。不过高峰期排队时间偏长，希望能增加取餐窗口或者线上预订，节省大家午休时间。",
        "x": 300.0, "y": 840.0, "emotion": "neutral", "likes": 0,
    },
    {
        "author": "z_demo",
        "text": "这段时间 IT 服务台的响应速度明显变快了，报修当天基本都能解决。",
        "x": 1560.0, "y": 780.0, "emotion": "positive", "likes": 2,
    },
]


def seed_card_id(index: int) -> str:
    return f"seed-card-{index:02d}"


def _liker_usernames(author_username: str, count: int) -> list[str]:
    others = [user["username"] for user in DEMO_USERS if user["username"] != author_username]
    return others[:count]


async def run_seed(reset: bool = False) -> dict[str, int]:
    async with AsyncSessionLocal() as db:
        if reset:
            await db.execute(delete(Like))
            await db.execute(delete(Card))
            await db.execute(delete(User))
            await db.commit()
            # Invalidate sessions of deleted users (ids will be reused).
            async for key in redis_client.scan_iter("sess:*"):
                await redis_client.delete(key)
            await redis_client.delete("wall:updated_at")
            # Uploaded avatars belong to the wiped accounts; remove orphaned files.
            avatar_service.clear_uploaded_avatars()
            # Rotate epoch + reset seq so connected clients detect the reset and resync.
            from app.services import realtime

            await realtime.rotate_epoch()
            logger.info("seed_reset_done", extra={"event": "seed_reset"})

        users_by_username: dict[str, User] = {}
        for spec in DEMO_USERS:
            user = await db.scalar(select(User).where(User.username == spec["username"]))
            if user is None:
                user = User(
                    username=spec["username"],
                    nickname=spec["nickname"],
                    password_hash=hash_password(DEMO_PASSWORD),
                    avatar_type=spec["avatar_type"],
                    avatar_value=spec["avatar_value"],
                    is_demo=True,
                )
                db.add(user)
                await db.flush()
            users_by_username[user.username] = user

        existing_ids = set((await db.scalars(select(Card.id))).all())
        created_ids: set[str] = set()
        for index, spec in enumerate(SEED_CARDS, start=1):
            card_id = seed_card_id(index)
            if card_id in existing_ids:
                continue
            # The label stays human-curated (regression fixture); the score is
            # pre-computed by the M4 rule engine and tests assert both agree.
            predicted = classify_text(spec["text"])
            if predicted.label != spec["emotion"]:
                logger.warning(
                    "seed_emotion_mismatch",
                    extra={
                        "event": "seed_emotion_mismatch",
                        "cardId": card_id,
                        "curated": spec["emotion"],
                        "predicted": predicted.label,
                        "score": predicted.score,
                    },
                )
            db.add(
                Card(
                    id=card_id,
                    author_id=users_by_username[spec["author"]].id,
                    content_html=html.escape(spec["text"]),
                    content_text=spec["text"],
                    x=spec["x"],
                    y=spec["y"],
                    rotation=rotation_for(card_id),
                    emotion=spec["emotion"],
                    emotion_score=predicted.score,
                    created_at=SEED_TIME,
                    updated_at=SEED_TIME,
                )
            )
            created_ids.add(card_id)
        await db.flush()

        card_ids = existing_ids | created_ids
        likes_created = 0
        for index, spec in enumerate(SEED_CARDS, start=1):
            card_id = seed_card_id(index)
            if card_id not in card_ids:
                continue
            for username in _liker_usernames(spec["author"], spec.get("likes", 0)):
                user_id = users_by_username[username].id
                existing_like = await db.scalar(
                    select(Like.card_id).where(Like.card_id == card_id, Like.user_id == user_id)
                )
                if existing_like is None:
                    db.add(Like(card_id=card_id, user_id=user_id, created_at=SEED_TIME))
                    likes_created += 1

        await db.commit()

    summary = {
        "users": len(users_by_username),
        "cards_created": len(created_ids),
        "likes_created": likes_created,
    }
    logger.info("seed_done", extra={"event": "seed_done", **summary})
    return summary


async def _main(reset: bool) -> None:
    try:
        await run_seed(reset=reset)
    finally:
        await redis_client.aclose()
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed demo data for WishingWall")
    parser.add_argument("--reset", action="store_true", help="wipe all business data and re-seed")
    args = parser.parse_args()
    configure_logging()
    asyncio.run(_main(reset=args.reset))


if __name__ == "__main__":
    main()
