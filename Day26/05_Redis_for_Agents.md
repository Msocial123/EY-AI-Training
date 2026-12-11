# 05 - Redis for Agents

## 5.1 What is Redis?
**What.** An in-memory data-structure server. You store values under **keys**; each value has a *type* (string, hash, list,
set, sorted set, stream...) with commands that work on that type atomically. Data lives in RAM (fast, sub-millisecond) and
can optionally be persisted to disk. It is **not** a replacement for your main database.

**Why for agents.** Agent systems have lots of small, shared, short-lived state that many processes must see at once:
conversation windows, rate-limit counters, locks, cached tool results, job status, queues. That is exactly Redis's strength.

**Real-time use case.** Ten API servers and four workers all serve the same customers. A customer's chat window, the
per-user request counter, the circuit-breaker state and the job queue must be *the same for all of them* - so they live in Redis.

## 5.2 Data types and the agent job each does (all executed)
| Type | Key commands | Agent use in this pack |
|---|---|---|
| **String** | `SET k v EX 60`, `GET`, `INCR`, `SET ... NX` | Cache, counters, locks, idempotency keys, rate limits |
| **List** | `RPUSH`, `LRANGE`, `LTRIM`, `LLEN` | Conversation window (`mem:short:<session>`) |
| **Hash** | `HSET key field val`, `HGETALL` | Job record: `status`, `customer_id`, `result` |
| **Sorted set** | `ZADD`, `ZREMRANGEBYSCORE`, `ZRANGE` | Active-session index; priority queues; leaderboards |
| **Stream** | `XADD`, `XREADGROUP`, `XACK`, `XPENDING` | Durable event queue (Guide 07) |
| **Pub/Sub** | `PUBLISH`, `SUBSCRIBE` | Fire-and-forget notifications (no persistence) |
| **TTL** | `EXPIRE`, `TTL`, `SET ... EX` | Everything that should not live forever |

## 5.3 Connecting (redis-py 8.x)
```python
import redis
r = redis.Redis.from_url("redis://localhost:6379/0", decode_responses=True)   # decode_responses -> str instead of bytes
r.ping()
r.set("greeting", "hello", ex=5)      # expires in 5 s
r.get("greeting"); r.ttl("greeting")
```
Async (for `async def` code):
```python
import redis.asyncio as aredis
r = aredis.Redis.from_url("redis://localhost:6379/0", decode_responses=True)
await r.set("k", "v", ex=5); await r.get("k")
```
Our `redis_client.get_redis()` returns a real client when Redis is reachable and **`fakeredis`** otherwise, and tells you
which (`real-redis 7.0.15` here). fakeredis is an in-process imitation for tests; it is not a server and not proof of production behaviour.

Run a local server: `docker run -p 6379:6379 redis:7` (or `docker compose up -d redis` with the provided file). Managed
options exist on every cloud (e.g. Azure Cache for Redis) - connection strings and TLS settings differ; not run here.

## 5.4 The five patterns (`code/redis_patterns.py`, tested on real Redis and fakeredis)

### 1. Cache-aside with TTL
**Why.** A slow or rate-limited, read-only tool (interest-rate lookup) need not be called every time.
```python
def cached_call(r, key, ttl_s, compute):
    hit = r.get(f"cache:{key}")
    if hit is not None:
        return json.loads(hit), "hit"
    value = compute()
    r.set(f"cache:{key}", json.dumps(value), ex=ttl_s)
    return value, "miss"
```
Observed: two calls -> `miss` then `hit`, compute ran once. **Never cache** side-effecting calls or per-user private data under a shared key.

### 2. Distributed lock
**Why.** Only one worker should generate the statement for customer C1 at a time.
```python
acquired = r.set("lock:report:C1", token, nx=True, ex=10)     # NX: only if absent, EX: auto-release if the holder dies
# release ONLY if we still own it (compare the token), otherwise we may free someone else's lock after our TTL expired:
with r.pipeline() as p:
    p.watch(key)
    if p.get(key) == token:
        p.multi(); p.delete(key); p.execute()
```
Observed: second acquirer got `False`; a non-owner's release returned `False`; the owner's returned `True`. A lock with a TTL is a
**best-effort** tool (a paused process can outlive its TTL); for correctness-critical work also use idempotent operations.

### 3. Counter with expiry (rate limits, daily token budgets)
```python
key = f"budget:{user}:{time.strftime('%Y%m%d')}"
used = r.incrby(key, tokens); r.expire(key, 2 * 86400)
allowed = used <= daily_limit
```
`INCR`/`INCRBY` are atomic - two workers incrementing at once never lose an update (a Python `get` + `set` would).

### 4. Hash for records
```python
r.hset(f"job:{job_id}", mapping={"status": "running", "customer_id": "C1"})
r.hgetall(f"job:{job_id}")
```

### 5. Sorted set for "recent activity"
```python
r.zadd("sessions:active", {session_id: time.time()})
r.zremrangebyscore("sessions:active", 0, time.time() - idle_s)    # drop idle sessions
```

## 5.5 Key naming
Use a consistent, colon-separated scheme: `<purpose>:<scope>:<id>` -> `mem:short:s-123`, `job:<uuid>`, `idem:transfer:<key>`,
`rl:chat:<user>:<minute>`. **Include the tenant/user in keys that hold private data.** Avoid `KEYS *` in production
(blocks the server) - use `SCAN`.

## 5.6 Operating Redis
| Topic | Guidance |
|---|---|
| **Persistence** | None by default for caches; **AOF** (`--appendonly yes`) or RDB snapshots if queues/jobs must survive a restart. Even AOF can lose the last second |
| **Memory** | RAM is finite. Set `maxmemory` and an eviction policy for cache-only instances; for queues/memory you cannot evict, so size it and cap streams with `MAXLEN` |
| **Security** | Never expose Redis to the internet. Use passwords/ACLs, TLS (`rediss://`), private networking. Redis stores plaintext - do not put raw secrets/PII in it without need |
| **High availability** | Replicas + failover (Sentinel/Cluster/managed) - not run here |
| **Atomicity** | Single commands are atomic; for multi-step logic use transactions (`MULTI`), `WATCH`, or Lua scripts |
| **Timeouts** | Set `socket_timeout`; a hung Redis must not hang every request |
| **Fail behaviour** | Decide it: if Redis is down, should chat fail closed (safer) or run without memory? Our `/health` returns 503 |

## 5.7 Redis vs the alternatives
| Need | Redis | Alternative |
|---|---|---|
| Fast shared state, counters, locks | Yes | Memcached (no data structures), DB (slower) |
| Durable system of record | **No** | Postgres, etc. |
| Durable event log, replay, huge throughput, many consumers | Streams OK to moderate scale | Kafka / Event Hubs |
| Complex routing, per-message ack/retry semantics | Streams (manual) | RabbitMQ / Service Bus |
| Semantic memory search | Possible with vector features | pgvector, Azure AI Search, dedicated vector DB |

## 5.8 Common mistakes
1. Treating Redis as the only copy of important data.
2. No TTL on session/cache keys -> memory fills.
3. Read-modify-write in Python instead of atomic commands.
4. Shared global keys without a user/tenant component.
5. Exposing Redis publicly or with no password.
6. Using `KEYS *` on a busy server.

## 5.9 Quick check
1. Why `SET ... NX EX` for a lock? (Atomic "create if absent" and automatic expiry.)
2. Which type for a conversation window? (List.) For job status? (Hash.) For a durable queue? (Stream.)
3. Why `INCR` instead of get-then-set? (Atomic; no lost updates between workers.)
4. Is fakeredis proof your code works on Redis? (No - it is an imitation; test on a real server too.)
