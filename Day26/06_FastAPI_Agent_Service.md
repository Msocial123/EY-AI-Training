# 06 - FastAPI: the Agent as a Web Service

## 6.1 What and why
**What.** FastAPI is a Python web framework for building HTTP APIs. You write normal Python functions; FastAPI turns them
into endpoints, validates requests with **pydantic** models, and generates interactive docs at `/docs` automatically.
It runs on an ASGI server such as **uvicorn**.

**Why for agents.** Almost every product needs the agent reachable over HTTP: a web app, a mobile app, Teams bot, another
service. FastAPI gives you, with little code: input validation (so the model/user cannot send garbage), authentication hooks,
rate limiting via dependencies, streaming responses, and clean separation between *accepting* work and *doing* it.

**Real-time use case.** `POST /chat` answers short questions immediately; `POST /jobs` accepts a long report request, returns a
job id in milliseconds, and a worker finishes it later.

## 6.2 The service we built (`code/agent_service.py`, executed)
| Endpoint | Purpose | Notes |
|---|---|---|
| `GET /health` | Liveness + Redis check | Returns 503 if Redis is down |
| `POST /chat` | One agent turn | API key, per-user rate limit, memory, tools |
| `POST /chat/stream` | Same, streamed as Server-Sent Events | `step` events then a `final` event |
| `POST /memory/facts` | User states a fact -> long-term memory | 201 |
| `DELETE /memory/{user_id}` | Forget the user | Compliance path |
| `POST /jobs` | Queue a long task | **202 Accepted** + job id |
| `GET /jobs/{id}` | Poll status/result | 404 for unknown id |

## 6.3 Core FastAPI syntax, with our code

### Request validation with pydantic
```python
class ChatIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    user_id:    str = Field(min_length=1, max_length=64)
    message:    str = Field(min_length=1, max_length=2000)

@app.post("/chat")
def chat(body: ChatIn): ...
```
An empty `message` returns **422 Unprocessable Entity** automatically (tested). Always cap lengths - a 5 MB "message" costs tokens and money.

### Dependencies: reusable guards (authentication, rate limits)
```python
def require_key(x_api_key: str = Header(default="")):
    if x_api_key != SERVICE_KEY:
        raise HTTPException(status_code=401, detail="missing or wrong API key")

def rate_limit(body: ChatIn):
    key = f"rl:chat:{body.user_id}:{int(time.time() // 60)}"
    n = r.incr(key); 
    if n == 1: r.expire(key, 61)
    if n > chat_rate_per_min:
        raise HTTPException(status_code=429, detail="too many requests", headers={"Retry-After": "60"})

@app.post("/chat", dependencies=[Depends(require_key), Depends(rate_limit)])
def chat(body: ChatIn): ...
```
Observed (limit 3/min in tests): responses `200, 200, 200, 429`. No key -> `401`. The same dependency protects many routes.
Real services use OAuth2/JWT (Microsoft Entra ID, Auth0, etc.) instead of one static key - the hook is the same.

### Status codes that matter
| Code | When |
|---|---|
| 200 | Success |
| 201 | Created (a stored fact) |
| **202** | **Accepted** - work queued, not finished |
| 401 / 403 | Not authenticated / not allowed |
| 404 | Unknown job |
| 422 | Validation failed |
| 429 | Rate limited (+ `Retry-After`) |
| 503 | Dependency (Redis) unavailable |

### The 202 + polling pattern (long-running work)
```python
@app.post("/jobs", status_code=202, dependencies=[Depends(require_key)])
def create_job(j: JobIn):
    job_id = str(uuid.uuid4())
    r.hset(f"job:{job_id}", mapping={"status": "queued", "customer_id": j.customer_id})
    queue.publish("statement.requested", {"job_id": job_id, "customer_id": j.customer_id}, event_id=job_id)
    return {"job_id": job_id, "status": "queued"}

@app.get("/jobs/{job_id}")
def job_status(job_id: str):
    data = r.hgetall(f"job:{job_id}")
    if not data: raise HTTPException(status_code=404, detail="unknown job")
    ...
```
Observed over real HTTP with a separate worker process: `{"job_id": ..., "status": "queued"}` then, ~2 s later,
`{"status": "done", "result": {"customer_id": "C1", "active_loans": 1, "total_emi_paid": 47073.48}}`.
Instead of polling you can add a webhook callback or push through WebSocket/SSE.

### Streaming with Server-Sent Events
**Why.** Agents are slow; showing progress ("calling get_customer_loans...") feels faster and builds trust.
```python
from fastapi.responses import StreamingResponse

@app.post("/chat/stream")
def chat_stream(body: ChatIn):
    def gen():
        res = _run(body)
        for s in res.steps:
            yield f"event: step\ndata: {json.dumps({'tool': s.action})}\n\n"
        yield f"event: final\ndata: {json.dumps({'answer': res.answer})}\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream")
```
Note: in our demo the agent finishes *before* streaming begins (the stand-in model is instant). With a real model you would
yield each step as it happens (and stream tokens). The test confirms the event order: all `step` events, then `final`.

### `def` vs `async def` endpoints
- A plain `def` endpoint runs in a **thread pool**, so blocking calls (sync `redis`, `sqlite3`, `httpx.Client`) do not freeze the server. Our service uses `def` with sync clients - correct and simple.
- `async def` runs on the event loop; use it **only** with async libraries (`redis.asyncio`, `httpx.AsyncClient`). A blocking call inside `async def` stalls *every* request.
- Mixing is the classic bug: `async def` + `time.sleep()` / sync DB call.

### App factory and dependency injection of resources
`create_app(r, db_path, core_client, llm=...)` receives Redis, the DB path, the HTTP client and the model as **arguments**. That is why
the same app runs in tests (fakeredis + TestClient + scripted model) and in production (`serve.py`: real Redis + `httpx.Client` + real model).

### Lifespan (startup/shutdown)
For resources that must open and close with the server:
```python
from contextlib import asynccontextmanager
@asynccontextmanager
async def lifespan(app):
    app.state.pool = open_pool()      # startup
    yield
    app.state.pool.close()            # shutdown
app = FastAPI(lifespan=lifespan)
```
(Shown for reference; our demo creates resources before the app.)

### Background tasks - and why they are not enough
`BackgroundTasks` runs a function after the response **inside the same process**. If the process restarts, the work is gone,
there is no retry, and it competes with request handling. Use it for trivial things (write an audit line); use a **queue + worker**
for agent jobs (Guide 07).

## 6.4 Running it for real
```bash
uvicorn serve:app --port 8000                         # dev
uvicorn serve:app --host 0.0.0.0 --port 8000 --workers 4   # several processes (not run here)
```
Executed here: **three separate processes** - `uvicorn core_banking_api:app --port 9000`, `uvicorn serve:app --port 8000`,
`python worker.py` - with real Redis; `curl` to `/health`, `/chat`, `/jobs` worked as described.
Because `--workers 4` creates 4 processes, **anything that must be shared (memory, limits, jobs) has to be in Redis/DB,
not in Python variables** - this is the reason the whole pack puts state in Redis.

Typical production extras (not run here): Docker image, TLS at a reverse proxy/gateway, CORS settings for browser clients,
structured logging with request ids, OpenTelemetry tracing, readiness vs liveness probes, graceful shutdown, autoscaling on queue length.

## 6.5 Testing FastAPI
`TestClient(app)` calls the app in-process (no server, no port):
```python
c = TestClient(create_app(r, db_path, core))
assert c.post("/chat", headers={"X-API-Key": SERVICE_KEY}, json={...}).status_code == 200
```
All behaviours above (401, 422, 429, 202, 404, streaming) are covered in `test_day26.py`.

## 6.6 Common mistakes
1. Blocking calls inside `async def` endpoints.
2. Doing 2-minute agent work inside the request.
3. No limits on message length or request rate (cost attacks).
4. Returning internal exceptions/stack traces to clients.
5. State in module-level Python variables when running more than one worker.
6. Hard-coding keys; using one shared key for all clients.

## 6.7 Quick check
1. Which status code means "accepted for later processing"? (202.)
2. Why is `def` + sync Redis fine here but `async def` + sync Redis is not? (`def` runs in a thread pool; `async def` would block the event loop.)
3. Why does `--workers 4` force state into Redis? (Four processes do not share memory.)
4. When is `BackgroundTasks` the wrong tool? (Anything that must survive restarts or be retried.)
