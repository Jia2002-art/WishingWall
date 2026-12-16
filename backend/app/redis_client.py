import redis.asyncio as aioredis

from app.config import settings

# redis-py clients are lazy: no connection is opened until the first command.
redis_client = aioredis.from_url(
    settings.redis_url,
    encoding="utf-8",
    decode_responses=True,
)
