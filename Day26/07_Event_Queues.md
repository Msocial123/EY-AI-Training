# 07 - Event Queues

## 7.1 What and why
**What.** A queue (or log) of *events* - small messages such as "statement requested for C1". **Producers** (the API) add
events; **consumers/workers** read them and do the work, independently and at their own pace.

**Why.**
1. **Don't make the user wait.** Accept fast (HTTP 202), process later.
2. **Absorb bursts.** 1,000 requests at 9 a.m. wait in the queue; 4 workers drain it. Without a queue the API falls over.
3. **Survive failure.** If a worker crashes, the event is still there for another worker.
4. **Scale independently.** Add workers without touching the API.
5. **Decouple.** The API need not know which agent or service handles the event.

**Real-time use case.** Month-end: 5,000 customers click "email my loan statement". Each needs DB reads, an agent summary and an
email. The API enqueues 5,000 events; a pool of workers processes them; failures retry; poison events go to a dead-letter stream for a human.

## 7.2 Choices
| Technology | Style | Notes (only Redis Streams and Pub/Sub were run here) |
|---|---|---|
| **Redis Streams** | Durable log + consumer groups | Great for moderate scale, already in your stack. **Executed** |
| Redis Pub/Sub | Fire-and-forget broadcast | No storage; offline subscribers miss messages. **Executed** |
| RabbitMQ | Broker with queues, routing, per-message ack | Mature work-queue semantics. Not run |
| Kafka / Azure Event Hubs | Distributed partitioned log, replay, huge throughput | For high volume and many independent consumers. Not run |
| Azure Service Bus / SQS | Managed queues with dead-lettering, sessions | Cloud-native. Not run |
| Celery / RQ / Arq | Task-queue libraries (often on Redis/RabbitMQ) | Higher-level "run this function later". Not run |
Choose the simplest that meets your volume, durability and replay needs; migrating later is easier if handlers are idempotent.

## 7.3 Redis Streams in 5 minutes (executed on real Redis 7.0.15)
| Command | Meaning |
|---|---|
| `XADD stream * field value ...` | Append an event; Redis assigns an id like `1796962177909-0` |
| `XGROUP CREATE stream group 0 MKSTREAM` | Create a consumer group (and the stream if needed) |
| `XREADGROUP GROUP g consumer COUNT 10 STREAMS stream >` | Read **new** events for this group; each goes to only one consumer |
| `XACK stream g id` | "Done" - remove from the group's pending list |
| `XPENDING stream g` / `XPENDING ... - + 100` | Delivered-but-not-acked events, with delivery counts and idle time |
| `XCLAIM stream g consumer min-idle id` | Take over a pending event (increments its delivery count) |
| `XADD ... MAXLEN ~ 10000` | Cap the length so memory cannot grow forever |

Mental model: **delivered** (read by a consumer) -> **pending** (waiting for ack) -> **acked** (finished). An un-acked event is never lost.

## 7.4 Our `EventQueue` (code/event_queue.py)
```python
q = EventQueue(r, stream="events:agent", group="workers", max_deliveries=3)
q.publish("statement.requested", {"job_id": jid, "customer_id": "C1"}, event_id=jid)
q.consume_once(handler, consumer="worker-1")        # new events
q.retry_pending(handler, consumer="worker-1", min_idle_ms=30_000)   # stuck/failed events; DLQ after max_deliveries
q.dead_letters()
```

### Guarantee: at-least-once -> handlers must be idempotent
An event can be delivered **more than once** (worker crashed after doing the work but before `XACK`; the producer retried the publish).
So processing "email the statement" twice must not email twice.

**How we handle it - and the bug we fixed.** First idea: `SET done:<id> NX` *before* running the handler; if it exists, skip.
Flaw: if the worker crashes **after** setting the marker but **before finishing**, the retry sees the marker, treats the event as
a duplicate, acknowledges it - **and the work is silently lost**. Fixed design (tested by `test_worker_crash_mid_handler_is_not_lost`):
```
done:<id>        written only AFTER the handler succeeds  -> a replay is a true duplicate: just ack it
processing:<id>  a short LEASE (60 s) while a worker runs it -> a second worker returns "busy" and leaves it pending
crash mid-work   -> only the lease exists; when it expires the event is reclaimed and run again
```
```python
if self.r.exists(f"done:{g}:{eid}"):                       # finished before -> ack and skip
    self.r.xack(...); return "duplicate"
if not self.r.set(f"processing:{g}:{eid}", "1", nx=True, ex=self.lease_s):
    return "busy"                                          # someone else is on it
try:    handler(...)
except: self.r.delete(f"processing:..."); return "error"   # stays pending -> retried
self.r.set(f"done:{g}:{eid}", "1", ex=86400); self.r.delete(f"processing:..."); self.r.xack(...); return "ok"
```
Even so, the *handler's own side effects* should be idempotent (Guide 02) - the lease narrows the window, it does not eliminate it.
(Choose `lease_s` longer than your slowest handler, or renew it.)

### Retries, poison messages and the dead-letter queue (executed)
A **poison event** (bad payload, bug) fails every time. Retrying forever blocks the queue and wastes money.
`retry_pending` checks `times_delivered`; at `max_deliveries` it copies the event to `events:agent:dlq` (with the failure info) and acks the original.
Observed: an always-failing handler ran **3 times**, then the event appeared in the DLQ and `pending` returned to 0.
Someone must watch the DLQ (alert, inspect, fix, replay).

### Crash recovery (executed)
A worker that read an event and died leaves it pending under its name. Another worker's `retry_pending` claims it and processes it - observed: `{'ok': 1}`.

## 7.5 The worker process (`worker.py`, executed)
```python
while True:
    s = q.consume_once(handler, consumer=NAME, count=10)
    q.retry_pending(handler, consumer=NAME, min_idle_ms=30_000)    # reclaim events idle for 30 s
    if not any(s.values()): time.sleep(0.5)
```
Run several copies with different `WORKER_NAME`s to share the stream. Production workers also handle shutdown signals
(finish the current event), emit metrics, and scale on queue length.

## 7.6 Pub/Sub vs Streams (executed contrast)
```python
r.publish("alerts", "lost: nobody was subscribed yet")     # nobody listening -> gone forever
ps = r.pubsub(); ps.subscribe("alerts")
r.publish("alerts", "delivered")                           # only this one reaches the subscriber
```
Observed `['delivered']`. Use **Pub/Sub** for live, loss-tolerant signals (UI refresh, cache invalidation). Use **Streams** for work you cannot lose.

## 7.7 Design checklist for agent events
- **Small payloads**: ids and parameters, not whole documents (store those in DB/object storage).
- **Versioned event types**: `statement.requested.v1`.
- **Event id = idempotency key** (we used the job id).
- **Ordering**: Streams keep order *per stream*, but retries and multiple consumers can reorder processing; do not rely on order unless you partition by key.
- **Backpressure**: cap queue length (`MAXLEN`) or reject new work when depth is too high; alert on queue age.
- **Observability**: log event id + trace id at publish and in the worker.
- **Security**: events may carry PII - encrypt in transit, limit retention, restrict who can read the DLQ.
- **Result delivery**: write the result to a place the API can read (here a Redis hash), or notify by webhook/SSE.

## 7.8 Common mistakes
1. Assuming exactly-once delivery.
2. Marking an event "done" before the work finishes.
3. Retrying forever (no dead-letter).
4. Acking before the work completes (a crash loses it).
5. Huge payloads in events.
6. Unbounded streams.
7. Using Pub/Sub for important work.

## 7.9 Quick check
1. What happens to an un-acked event if the worker dies? (It stays pending and can be reclaimed.)
2. Why is a "done" marker written after the work? (A marker written first would make a crashed worker's retry look like a duplicate.)
3. When does an event go to the DLQ? (After `max_deliveries` failed attempts.)
4. Pub/Sub vs Streams? (No persistence vs durable log with groups and acks.)
