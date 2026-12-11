"""Day 26 - The five Redis patterns an agent platform uses, in ~60 lines. Works on real Redis and fakeredis."""
from __future__ import annotations
import json
import time
import uuid
from typing import Callable
import redis


# 1) CACHE-ASIDE with TTL: cache expensive or rate-limited tool results (not side-effecting ones!)
def cached_call(r, key: str, ttl_s: int, compute: Callable[[], object]):
    hit = r.get(f"cache:{key}")
    if hit is not None:
        return json.loads(hit), "hit"
    value = compute()
    r.set(f"cache:{key}", json.dumps(value), ex=ttl_s)
    return value, "miss"


# 2) DISTRIBUTED LOCK: only one worker may run a critical section (e.g. one report per customer at a time)
class Lock:
    def __init__(self, r, name: str, ttl_s: int = 10):
        self.r, self.key, self.ttl, self.token = r, f"lock:{name}", ttl_s, uuid.uuid4().hex

    def acquire(self) -> bool:
        return bool(self.r.set(self.key, self.token, nx=True, ex=self.ttl))      # NX = only if absent; EX = auto-expire

    def release(self) -> bool:
        """Delete ONLY if we still own it (our token) - otherwise we could free someone else's lock after our TTL ran out."""
        with self.r.pipeline() as p:
            try:
                p.watch(self.key)
                if p.get(self.key) != self.token:
                    return False
                p.multi(); p.delete(self.key); p.execute()
                return True
            except redis.WatchError:
                return False


# 3) COUNTER with expiry: rate limits, daily token budgets per user
def spend_budget(r, user: str, tokens: int, daily_limit: int) -> bool:
    key = f"budget:{user}:{time.strftime('%Y%m%d')}"
    used = r.incrby(key, tokens)
    r.expire(key, 2 * 86400)
    return used <= daily_limit


# 4) HASH: a small record updated field by field (job status, session profile)
def set_job_status(r, job_id: str, **fields):
    r.hset(f"job:{job_id}", mapping=fields)


# 5) SORTED SET: a leaderboard / priority queue / recent-activity index (score = timestamp or priority)
def touch_session(r, session_id: str):
    r.zadd("sessions:active", {session_id: time.time()})

def expire_idle_sessions(r, idle_s: int) -> int:
    return r.zremrangebyscore("sessions:active", 0, time.time() - idle_s)


if __name__ == "__main__":
    from redis_client import get_redis
    r, kind = get_redis(); print(kind)
    calls = {"n": 0}
    def slow(): calls["n"] += 1; return {"rate": 8.5}
    print(cached_call(r, "rate:home", 60, slow), cached_call(r, "rate:home", 60, slow), "compute calls:", calls["n"])
    a, b = Lock(r, "report:C1"), Lock(r, "report:C1")
    print("lock a:", a.acquire(), "lock b:", b.acquire(), "b release (not owner):", b.release(), "a release:", a.release())
