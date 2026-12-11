# 02 - Tool Orchestration

## 2.1 What is tool orchestration?
**What.** The control layer between "the model asked to call tool X" and "tool X actually ran". The model only
*proposes* a call. The **orchestrator** decides whether it is allowed, how to run it safely, what to do when it fails,
and what result to hand back. (Do not confuse it with Day 25's *agent* orchestration, which coordinates several agents.)

**Why.** Tools are the dangerous, unreliable part of an agent: networks time out, APIs return 503, models send wrong
arguments, a payment tool must never run twice. Putting reliability in one orchestrator means every tool gets it, instead
of each tool author re-inventing (and getting wrong) retries and timeouts.

**Real-time use case.** The agent asks `transfer_funds`. The orchestrator: refuses without human approval, requires an
idempotency key so a retry cannot pay twice, rate-limits the tool, opens a circuit if the payment API keeps failing, and
logs every attempt.

## 2.2 The pipeline (`code/tool_orchestration.py`, executed on real Redis)
```
validate -> approval gate -> rate limit -> circuit breaker -> idempotency claim -> run (timeout) -> retry w/ backoff -> record
```
State (counters, breaker, idempotency) is in **Redis**, so every API server and worker shares it. Python-process memory
would give each worker its own separate limits.

```python
@dataclass
class ToolSpec:
    name: str
    fn: Callable
    timeout_s: float = 5.0
    retries: int = 2              # extra attempts after the first
    side_effect: bool = False     # writes / payments -> needs an idempotency key
    needs_approval: bool = False
    rate_limit_per_min: int = 60
    breaker_threshold: int = 3    # consecutive failures that open the circuit
    breaker_cooldown_s: int = 30
```
Three exception types drive all the decisions:
| Exception | Meaning | Orchestrator action |
|---|---|---|
| `TransientError` | Might work if repeated (timeout, 503, connection reset) | Retry with backoff |
| `PermanentError` | Will never work (bad input, 404, 401) | Fail immediately - do not retry |
| `ApprovalRequired` / `RateLimited` / `CircuitOpen` | Policy stops the call | Tell the model/user why |

## 2.3 Each guard - What, Why, Syntax

### Retry with exponential backoff
**Why.** Most outages are short. Waiting 0.2 s, 0.4 s, 0.8 s... gives the service time and avoids hammering it.
```python
for attempt in range(t.retries + 1):
    try:
        return run_tool()
    except TransientError:
        if attempt < t.retries:
            sleep(base * (2 ** attempt))        # 0.2, 0.4, 0.8 ...
```
Observed: a tool that failed twice then succeeded was called 3 times, sleeping `[0.2, 0.4]`. A `PermanentError` was called once.
Real systems also add **jitter** (a little randomness) so many clients do not retry at the same instant.

### Timeout
```python
future = pool.submit(t.fn, **args)
result = future.result(timeout=t.timeout_s)      # raises concurrent.futures.TimeoutError
```
**Honest limitation:** Python cannot kill a running thread. After the timeout our orchestrator *stops waiting*; the function may
still finish in the background. For real cancellation set the library's own timeout (`httpx.Client(timeout=5.0)`, DB statement timeout).

### Circuit breaker
**What.** After N consecutive failures stop calling the tool for a cooldown and fail instantly. **Why.** Protects a struggling
service from more load and protects your agent from waiting on something that is down. Implemented with two Redis keys:
```python
fails = self.r.incr(f"cb:fails:{name}")
if fails >= threshold:
    self.r.set(f"cb:open:{name}", "1", ex=cooldown)   # open; the key expiring = automatic retry later
```
Observed: after 2 timeouts the third call raised `CircuitOpen` without running the tool.

### Rate limit
```python
key = f"rl:{name}:{int(time.time() // 60)}"       # one counter per minute
n = r.incr(key); 
if n == 1: r.expire(key, 61)
if n > limit: raise RateLimited(...)
```
This is a **fixed window**: a burst straddling a minute boundary can briefly allow up to 2x the limit. Sliding-window or token-bucket
(Lua script or sorted set) are stricter. Good enough for protecting a tool from a runaway loop.

### Idempotency (the most important guard for side effects)
**What.** The same request carries the same **idempotency key**; the second time, return the stored result instead of acting again.
**Why.** Retries, double-clicks and re-delivered queue events *will* repeat calls. Paying twice is not acceptable.
```python
if not r.set(f"idem:{tool}:{key}", '{"state":"running"}', nx=True, ex=86400):   # claim atomically (NX)
    stored = json.loads(r.get(...))
    if stored["state"] == "done":
        return stored["result"]            # replay: no second execution
...
r.set(f"idem:{tool}:{key}", json.dumps({"state": "done", "result": result}), ex=86400)
```
Observed: `transfer` called twice with key `k1` ran **once**; the log showed `ok` then `cached`. On failure the key is released so a later retry can run.
Where the key comes from: the client generates it per user action (e.g. a UUID in the request), or derive it from the business intent (`loan-L1-emi-2026-12`).

### Approval gate
```python
if t.needs_approval and not approved:
    raise ApprovalRequired(f"{name} needs human approval")
```
The *calling code* (a human click, a ticket) sets `approved=True` - **never** the model. A model must not be able to approve itself.

### Parallel calls
When the model requests several independent tools at once, run them concurrently; one failure must not cancel the rest.
```python
def call_many(self, calls):
    def one(c):
        try:   return {"tool": c[0], "ok": True,  "result": self.call(c[0], c[1])}
        except Exception as e: return {"tool": c[0], "ok": False, "error": f"{type(e).__name__}: {e}"}
    return list(self._pool.map(one, calls))      # order preserved
```
Do **not** parallelise calls that depend on each other (use the loan id from step 1 in step 2) or that write to the same record.

### Result trimming and caching
- **Trim** results before they go back to the model (return `balance`, not the 5 KB raw payload): fewer tokens, less leakage.
- **Cache** read-only, slow or rate-limited results in Redis with a TTL (`cached_call` in `redis_patterns.py`). Never cache side-effecting calls.

## 2.4 Errors are observations, not crashes
Day 24's loop turns a failed tool into `Observation: ERROR: ...` so the model can recover. Keep the message **useful but safe**
("HTTP 404: account not found" - yes; stack traces, URLs with tokens - no). In the service, asking for `ACC-9` produced
`ERROR: account_balance failed: PermanentError: HTTP 404: account not found` as the observation.

## 2.5 Common mistakes
1. Retrying `PermanentError`s (a 404 will still be a 404).
2. Retrying a side-effecting call without an idempotency key.
3. Keeping rate-limit or breaker state in a Python dict when you run more than one worker.
4. Letting the model supply the approval flag, API URL or auth header.
5. Believing a thread timeout cancels the work.
6. Returning huge raw API responses to the model.

## 2.6 Quick check
1. Which errors are retried? (Transient only.)
2. Why does a payment tool need an idempotency key *and* approval? (Key stops duplicates from retries; approval stops unwanted actions.)
3. What opens a circuit breaker and what closes it? (N consecutive failures; the cooldown key expiring.)
4. Why Redis for breaker and limiter state? (Shared across all workers.)
