# 08 - Putting It Together: Production Checklist, Labs, Quiz, Cheatsheet

## 8.1 The request journey (what our capstone does)
1. Client calls `POST /chat` with an API key.
2. FastAPI validates the body (422 if bad), checks the key (401), applies the per-user rate limit in Redis (429).
3. **Memory:** load facts (SQLite) + summary and recent turns (Redis list), assemble a prompt within a token budget.
4. **Agent loop** (Day 24) decides to call a tool.
5. **Orchestrator:** approval, rate limit, circuit breaker, idempotency, timeout, retries.
6. **Tool** runs: read-only DB query, or external API call (mapping 404/503 to permanent/transient errors).
7. Result trimmed, observation returned to the loop; final answer returned; both turns saved (PII redacted).
8. Long task? `POST /jobs` -> hash + stream event -> `202`. A worker consumes it (lease, handler, done marker, ack) and writes the result; the client polls `GET /jobs/{id}`.

## 8.2 Production checklist
**Memory**
- [ ] Keys namespaced by user/tenant; a cross-user test exists
- [ ] TTLs on sessions; window/summary limits; PII redaction; delete path covers every store
- [ ] Only user-stated facts persisted; tool/document text never stored as instructions

**Tools**
- [ ] Every tool: timeout, retry policy, transient/permanent errors
- [ ] Side-effect tools: idempotency key + approval + audit log
- [ ] DB access read-only by default, parameterised, dedicated low-privilege user
- [ ] Secrets in a secret manager; never in prompts, logs or code

**Chains**
- [ ] Typed contracts at every hop; compensation (saga) for side effects; irreversible steps last

**Redis**
- [ ] Private network + auth + TLS; persistence decided (AOF?) for queues; `maxmemory` set
- [ ] Behaviour defined when Redis is down; separate Redis (or DB number) for tests

**FastAPI**
- [ ] Validation limits; real auth (OAuth/JWT); rate limits; structured error responses (no stack traces)
- [ ] Health and readiness endpoints; graceful shutdown; request/trace ids

**Queues**
- [ ] Idempotent handlers; lease + done marker; retry limit; DLQ monitored; queue length capped and alerted
- [ ] Worker concurrency and autoscaling plan

**Cross-cutting**
- [ ] Tests: unit (fakeredis) + integration on real Redis; failure injection (crash mid-event, flaky API, Redis down)
- [ ] Cost budget per user/day; dashboards for latency, error rate, queue depth, tool failure rate
- [ ] Versions pinned; upgrade notes read

## 8.3 Labs (all run locally; 20-45 minutes each)
**Lab 1 - Memory window.** Change `max_messages` to 2 and send 6 messages. Print `history()` and `summary()`. Then replace
`default_summarizer` with a function that keeps *only numbers* found in the old messages (amounts, ids). Add a test.

**Lab 2 - A guarded tool.** Add a `waive_fee(customer_id, amount)` tool with `side_effect=True, needs_approval=True`. Prove with
tests that (a) it refuses without approval, (b) it requires an idempotency key, (c) calling twice with the same key executes once.

**Lab 3 - Break and recover.** Start `uvicorn core_banking_api:app`, `uvicorn serve:app`, and **two** workers (`WORKER_NAME=a`, `WORKER_NAME=b`).
Enqueue 20 jobs with a loop of `curl`s. Stop one worker mid-way with Ctrl+C. Confirm every job still reaches `done`, and find out which worker handled which (add the worker name to the job hash).

**Lab 4 - Poison event.** Publish an event of an unknown type (`q.publish("bogus", {})`). Show it going through 3 deliveries and into the DLQ. Write a tiny `replay_dead_letters()` that republishes DLQ entries after a fix.

**Lab 5 - Safe text-to-SQL.** Extend `safe_select` to reject `UNION` and to require a `WHERE customer_id = ?`-style filter for the `transactions` table. Write attack tests; then explain in two sentences why the read-only connection is still needed.

## 8.4 Quiz (answers below)
1. Which memory layer is rebuilt for every single model call?
2. Give two reasons not to store a model's *inference* about a user as a fact.
3. Which Redis type holds a conversation window? A job record? A durable event queue?
4. Why must a payment tool take an idempotency key?
5. Which HTTP statuses should the API tool treat as transient? As permanent?
6. What does a circuit breaker do, and which Redis feature closes it automatically?
7. Why does Python's `future.result(timeout=...)` not truly cancel a slow call?
8. How do typed contracts help a chain? Where are they checked?
9. In a saga, why is the email step last?
10. Why is a keyword filter on SQL not sufficient protection?
11. Status code for "accepted for later processing"? Why is `BackgroundTasks` the wrong tool for agent jobs?
12. Why does running uvicorn with 4 workers force you to keep state in Redis?
13. Explain at-least-once delivery and what it demands of handlers.
14. What goes wrong if a "done" marker is written before the work, and how does the lease fix it?
15. Pub/Sub or Streams for "generate and email statements"? Why?

**Answers.**
1. Working memory (the assembled prompt).
2. Guesses can be wrong/unverifiable; they can embed bias or sensitive inferences; user cannot correct what they never said; privacy risk.
3. List; hash; stream.
4. Retries and duplicate deliveries would otherwise pay twice; the key makes repeats return the stored result.
5. Transient: 429, 500, 502, 503, 504 and network timeouts. Permanent: 400, 401, 403, 404, 422.
6. Fails fast after N consecutive failures to protect the service and the agent; a key with an expiry (`SET ... EX`) reopens it after the cooldown.
7. Threads cannot be killed; the caller stops waiting but the function continues. Use the client library's own timeout.
8. Stop bad data early at the offending link; errors are clear and local. Validated on the receiving side of every hop.
9. It cannot be undone, so nothing should fail after it.
10. Filters have gaps (encoding tricks, dialect features); enforce least privilege at the connection/user level.
11. 202. Background tasks run in-process: lost on restart, no retry, compete with requests.
12. Processes do not share memory; limits, sessions and jobs would differ per process.
13. An event may arrive more than once; handlers must produce the same result if repeated (idempotent).
14. A crash after the marker leaves a retry that looks like a duplicate and is acked without the work done; the lease lets a crashed attempt expire and be re-run, and `done` is written only after success.
15. Streams: it must not be lost, needs retries/acks and multiple workers.

## 8.5 One-page cheatsheet
```
MEMORY    short: RPUSH/LRANGE/LTRIM + EXPIRE (window + summary)   long: DB rows, stated facts only, forget()
          working: build_context(token_budget): facts > summary > recent      LangGraph: checkpointer(thread) / store(namespace,key)
TOOLS     validate -> approve -> rate limit -> breaker -> idempotency -> timeout -> retry(backoff) -> trim result
          Transient = retry (429/5xx/timeout)     Permanent = stop (400/401/403/404/422)
CHAIN     typed contract at every hop (pydantic) | saga: undo in reverse | irreversible step LAST
DB        parameterised queries | validated SELECT | READ-ONLY connection / least-privilege user
REDIS     SET k v NX EX n (lock/idempotency)  INCR+EXPIRE (limits)  HSET (records)  ZADD (recent)  XADD/XREADGROUP/XACK (queue)
FASTAPI   pydantic body -> 422 | Depends(auth, rate_limit) | 202 + /jobs/{id} | StreamingResponse (SSE) | def vs async def
QUEUE     publish(event_id) -> consume -> lease -> handler -> done marker -> XACK
          error -> pending -> retry -> after N deliveries -> DLQ     delivery = AT-LEAST-ONCE -> idempotent handlers
RUN       uvicorn core_banking_api:app --port 9000 | uvicorn serve:app --port 8000 | python worker.py
TEST      pytest (fakeredis)   TEST_REDIS_URL=redis://host:6379/15 pytest   (flushes that db!)
```
