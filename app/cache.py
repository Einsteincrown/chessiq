import json
from typing import Any

from redis.asyncio import Redis

from app.config import get_settings


class Cache:
    def __init__(self, redis: Redis | None = None):
        self.redis = redis or Redis.from_url(get_settings().redis_url, decode_responses=True)

    async def get(self, key: str) -> Any | None:
        value = await self.redis.get(key)
        return json.loads(value) if value is not None else None

    async def set(self, key: str, value: Any, ttl: int) -> None:
        await self.redis.set(key, json.dumps(value, separators=(",", ":")), ex=ttl)

    async def ping(self) -> bool:
        return bool(await self.redis.ping())

    async def close(self) -> None:
        await self.redis.aclose()
