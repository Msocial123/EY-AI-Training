# Day 26 - Memory, Tool Orchestration, Agent Chaining, and the Middleware Around Agents

**Topics (as given):**
- Memory, tool orchestration, and agent chaining
- Connecting agents to APIs, databases, and external tools
- Middleware components: Redis, FastAPI, event queues

## Why this day matters
Days 24-25 built agents and multi-agent systems that live inside one Python process. A real agent product also needs
somewhere to **remember** things, a **safe way to call** APIs and databases, a **web API** in front of it, and a
**queue** for work that takes longer than an HTTP request. Day 26 is that surrounding platform. None of it is "AI" in
itself - it is the engineering that makes agents reliable, safe and scalable.

```
client --HTTP--> FastAPI
                   |-- auth + rate limit (Redis)
                   |-- memory: Redis (short) + DB (long)
                   |-- agent loop --> ORCHESTRATOR --> DB tool (read-only)
                   |                              '--> external API tool
                   '-- POST /jobs --> Redis STREAM --> worker --> result in Redis
```

## Files
| File | What you learn |
|---|---|
| `01_Agent_Memory.md` | Short-term, long-term and working memory; trimming, summarising, PII, forgetting; LangGraph checkpointer + store |
| `02_Tool_Orchestration.md` | Validation, retries, backoff, timeouts, circuit breaker, idempotency, approvals, rate limits, parallel calls |
| `03_Agent_Chaining.md` | Chains with typed contracts, routers, saga/compensation, failure handling |
| `04_Connecting_APIs_Databases_Tools.md` | HTTP API tools, database tools (injection-safe), read-only access, MCP link to Day 25 |
| `05_Redis_for_Agents.md` | Redis data types and the 5 patterns agents use (memory, cache, lock, counter, queue) |
| `06_FastAPI_Agent_Service.md` | Agent as a web service: validation, auth, 202 jobs, streaming, async vs sync, deployment |
| `07_Event_Queues.md` | Redis Streams, consumer groups, acks, retries, dead letters, idempotency; Pub/Sub vs Streams |
| `08_Production_Labs_Quiz_Cheatsheet.md` | Checklist, 5 labs, 15-question quiz with answers, cheatsheet |
| `code/` | 17 Python files (incl. 36 tests) + Docker Compose for Redis |

## HONEST LABELLING - what was actually executed
| Item | Status |
|---|---|
| Redis features (lists, TTL, streams, consumer groups, pub/sub, locks, counters) | **Executed against a real Redis 7.0.15 server** and again on `fakeredis` - all 36 tests pass on both |
| FastAPI agent service (chat, streaming, memory, jobs, auth, rate limit) | **Executed** in tests and as **three real processes** (uvicorn API, uvicorn mock bank, standalone worker) talking over real HTTP and real Redis |
| SQLite database tools, injection tests, read-only mode | **Executed** |
| External API tool (auth, 404/503 mapping, retries) | **Executed** against a mock FastAPI "core banking" service (not a real bank) |
| Orchestrator (retry, backoff, timeout, circuit breaker, idempotency, approval, rate limit) | **Executed** |
| Chaining with pydantic contracts and saga rollback | **Executed** |
| LangGraph checkpointer + store | **Executed** (in-memory versions) |
| The "model" in the service (`rule_policy_llm`) | **A keyword-based stand-in, NOT an LLM.** It proves the plumbing only. Summarisation is a stub; long-term recall uses keyword overlap, not embeddings (see Day 19) |
| Docker Compose, uvicorn multi-worker, Kafka / RabbitMQ / Azure Service Bus / Event Hubs / Postgres / pgvector | **Not run.** Mentioned for context; the compose file is provided untested here (no Docker daemon was used) |

## Things to know before you copy code
1. **Delivery is at-least-once.** Streams (and almost every queue) can deliver an event twice. Handlers must be idempotent.
   While preparing this pack a first version of our dedupe had a flaw (a "processed" marker written before the work, so a
   crashed worker's retry would be skipped). It was fixed with a *lease + done marker* and a regression test - Guide 07 shows why.
2. **Python cannot kill a thread.** A tool timeout in our orchestrator abandons the call; the function may keep running.
   For real cancellation use the library's own timeout (e.g. `httpx` `timeout=`).
3. **Tests only flush Redis when you ask.** They use `fakeredis` by default. `TEST_REDIS_URL=...` makes them use a real
   Redis and call `FLUSHDB` on it - point it at an empty, dedicated database.
4. The API keys in the code (`demo-key-123`, `svc-key-456`) are training placeholders. Real keys come from a secret manager.
5. Versions tested on 11 Dec 2026: Python 3.13, Redis server 7.0.15, redis-py 8.1.0, fakeredis 2.41.0, FastAPI 0.162.7,
   uvicorn 0.54.0, pydantic 2.13.5, LangGraph 1.3.0 (pinned in `code/requirements.txt`).

## Run it
```bash
cd code
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q                                      # 36 tests, uses fakeredis (no Redis install needed)

# optional: a real Redis (needs Docker)
docker compose up -d redis && export REDIS_URL=redis://localhost:6379/0
TEST_REDIS_URL=redis://localhost:6379/15 python -m pytest -q   # use an EMPTY db: tests flush it

python capstone_demo.py                                  # whole stack in one process
python redis_patterns.py                                 # cache / lock demo
python langgraph_memory_demo.py                          # LangGraph thread + store memory

# the real multi-process version (4 terminals)
uvicorn core_banking_api:app --port 9000                 # the "external" bank API
uvicorn serve:app --port 8000                            # the agent service
python worker.py                                         # background worker
curl -H "X-API-Key: svc-key-456" -H "Content-Type: application/json" \
     -d '{"session_id":"s","user_id":"u","message":"balance of ACC-1001"}' localhost:8000/chat
```

## Push to GitHub
```bash
cd EY-AI-Training && cp -r /path/to/Day26 . && git add Day26 && git commit -m "Add Day 26 materials" && git push
```
