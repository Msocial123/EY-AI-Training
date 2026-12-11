"""Day 26 - one place that decides which Redis we talk to.
Order: REDIS_URL (or redis://localhost:6379/0 if reachable) -> else fakeredis (in-process stand-in, NOT a real server).
`kind` tells you which one you got so demos and tests can label results honestly."""
from __future__ import annotations
import os
import redis


def get_redis(url: str | None = None) -> tuple[redis.Redis, str]:
    url = url or os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    try:
        r = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=0.5)
        r.ping()
        return r, f"real-redis {r.info()['redis_version']}"
    except Exception:
        import fakeredis
        return fakeredis.FakeRedis(decode_responses=True), "fakeredis (in-process stand-in)"


def get_async_redis(url: str | None = None):
    """Same idea for `async def` code (e.g. async FastAPI endpoints): redis.asyncio client, or fakeredis.aioredis."""
    import redis.asyncio as aredis
    url = url or os.environ.get("REDIS_URL", "redis://localhost:6379/0")
    try:
        probe = redis.Redis.from_url(url, socket_connect_timeout=0.5); probe.ping()
        return aredis.Redis.from_url(url, decode_responses=True), "real-redis (async)"
    except Exception:
        import fakeredis
        return fakeredis.FakeAsyncRedis(decode_responses=True), "fakeredis async (in-process stand-in)"
