"""Day 26 tests. Run: pytest -q
By default they use fakeredis (in-process). To test against a REAL Redis, point TEST_REDIS_URL at an EMPTY, dedicated
database - the tests call FLUSHDB on it:   TEST_REDIS_URL=redis://localhost:6399/0 pytest -q"""
import asyncio, json, os, tempfile, time
import pytest
from fastapi.testclient import TestClient

import bank_db, memory as mem
from agent_service import SERVICE_KEY, create_app, make_worker_handler
from api_tools import BankApiTool
from chaining import Assessment, ChainError, Link, LoanRequest, Offer, Saga, run_chain
from core_banking_api import API_KEY, create_core_app
from event_queue import EventQueue, pubsub_demo
from tool_orchestration import (ApprovalRequired, CircuitOpen, Orchestrator, PermanentError, RateLimited, ToolSpec, TransientError)


@pytest.fixture
def r():
    url = os.environ.get("TEST_REDIS_URL")
    if url:
        from redis_client import get_redis
        client, kind = get_redis(url)
        assert "real" in kind, "TEST_REDIS_URL set but Redis unreachable"
    else:
        import fakeredis
        client = fakeredis.FakeRedis(decode_responses=True)
    client.flushdb()
    yield client
    client.flushdb()


@pytest.fixture
def db_path():
    p = os.path.join(tempfile.mkdtemp(), "bank.db"); bank_db.init_db(p); return p


@pytest.fixture
def core():
    return TestClient(create_core_app(), base_url="http://core-bank", headers={"X-API-Key": API_KEY})


# ---------------- database safety ----------------
def test_parameterised_query_resists_injection(db_path):
    con = bank_db.connect_readonly(db_path)
    assert bank_db.get_customer_loans(con, "C1' OR '1'='1") == []           # treated as a VALUE, matches nothing
    assert len(bank_db.get_customer_loans(con, "C1")) == 2

def test_safe_select_blocks_dangerous_sql(db_path):
    con = bank_db.connect_readonly(db_path)
    assert bank_db.safe_select(con, "select name from customers order by name")[0]["name"] == "Asha Rao"
    for bad in ["delete from loans", "select * from customers; drop table loans", "select * from sqlite_master",
                "select * from customers -- x", "update loans set status='closed'"]:
        with pytest.raises(bank_db.UnsafeSQL):
            bank_db.safe_select(con, bad)

def test_connection_is_read_only(db_path):
    con = bank_db.connect_readonly(db_path)
    with pytest.raises(Exception, match="readonly"):
        con.execute("DELETE FROM loans")

def test_row_cap(db_path):
    con = bank_db.connect_readonly(db_path)
    assert len(bank_db.safe_select(con, "select * from transactions", max_rows=2)) == 2


# ---------------- memory ----------------
def test_short_term_window_summary_ttl_and_pii(r):
    m = mem.ShortTermMemory(r, "s", max_messages=4, ttl_seconds=100)
    for i in range(7):
        m.add("user" if i % 2 == 0 else "assistant", f"turn {i} my card is 4111 1111 1111 1111")
    h = m.history()
    assert len(h) == 4 and h[0]["content"].startswith("turn 3")
    assert "turn 0" in m.summary() and "4111" not in m.summary() and "4111" not in json.dumps(h)
    assert 0 < r.ttl(m.key) <= 100

def test_long_term_only_stated_and_forget():
    lt = mem.LongTermMemory()
    assert lt.remember("u", "language", "Hindi") is True
    assert lt.remember("u", "hobby", "cars", source="inferred") is False
    assert lt.recall("u", "which language?") == [("language", "Hindi")]
    assert lt.forget("u") == 1 and lt.recall("u", "language") == []

def test_context_respects_token_budget(r):
    m = mem.ShortTermMemory(r, "s", max_messages=50)
    for i in range(30):
        m.add("user", "word " * 20)
    ctx = mem.build_context(m, mem.LongTermMemory(), "u", "q", token_budget=100)
    assert mem.approx_tokens(ctx) <= 120

def test_langgraph_thread_and_store_memory():
    import langgraph_memory_demo as d
    a, b, c = d.demo()
    assert "1 human" in a and "2 human" in b and "1 human" in c


# ---------------- tool orchestration ----------------
def make_orch(r, tools, sleeps=None):
    return Orchestrator(r, tools, sleep=(sleeps.append if sleeps is not None else (lambda s: None)))

def test_retry_with_exponential_backoff(r):
    n = {"c": 0}
    def flaky():
        n["c"] += 1
        if n["c"] < 3: raise TransientError("503")
        return "ok"
    sleeps = []
    o = make_orch(r, [ToolSpec("t", flaky, retries=3)], sleeps)
    assert o.call("t", {}) == "ok" and n["c"] == 3 and sleeps == [0.2, 0.4]

def test_permanent_error_not_retried(r):
    n = {"c": 0}
    def bad():
        n["c"] += 1; raise PermanentError("404")
    o = make_orch(r, [ToolSpec("t", bad, retries=3)])
    with pytest.raises(PermanentError): o.call("t", {})
    assert n["c"] == 1

def test_timeout_then_circuit_opens(r):
    o = make_orch(r, [ToolSpec("slow", lambda: time.sleep(0.5), timeout_s=0.05, retries=0, breaker_threshold=2)])
    for _ in range(2):
        with pytest.raises(TransientError): o.call("slow", {})
    with pytest.raises(CircuitOpen): o.call("slow", {})

def test_idempotency_and_approval(r):
    paid = []
    o = make_orch(r, [ToolSpec("pay", lambda amt: paid.append(amt) or {"paid": amt}, side_effect=True, needs_approval=True)])
    with pytest.raises(ApprovalRequired): o.call("pay", {"amt": 5}, idempotency_key="k")
    with pytest.raises(PermanentError): o.call("pay", {"amt": 5}, approved=True)             # key missing
    assert o.call("pay", {"amt": 5}, idempotency_key="k", approved=True) == {"paid": 5}
    assert o.call("pay", {"amt": 5}, idempotency_key="k", approved=True) == {"paid": 5}
    assert paid == [5]                                                                         # executed ONCE

def test_rate_limit(r):
    o = make_orch(r, [ToolSpec("t", lambda: 1, rate_limit_per_min=2)])
    o.call("t", {}); o.call("t", {})
    with pytest.raises(RateLimited): o.call("t", {})

def test_parallel_calls_isolate_failures(r):
    o = make_orch(r, [ToolSpec("a", lambda: 1), ToolSpec("b", lambda: (_ for _ in ()).throw(PermanentError("x")))])
    out = o.call_many([("a", {}), ("b", {}), ("a", {})])
    assert [x["ok"] for x in out] == [True, False, True]


# ---------------- external API tool ----------------
def test_api_tool_status_mapping(core):
    t = BankApiTool(core)
    assert t.account_balance("ACC-1001")["balance"] == 150000.0
    with pytest.raises(PermanentError): t.account_balance("NOPE")
    with pytest.raises(TransientError): t.flaky("k1", fail_first=1)
    with pytest.raises(PermanentError):
        BankApiTool(TestClient(create_core_app(), base_url="http://x")).product_rate("home")   # no API key -> 401

def test_orchestrator_retries_flaky_api_until_success(r, core):
    t = BankApiTool(core)
    o = make_orch(r, [ToolSpec("flaky", t.flaky, retries=3)])
    assert o.call("flaky", {"key": "retry-demo", "fail_first": 2})["calls_needed"] == 3


# ---------------- chaining ----------------
def _links(risk="low"):
    return [Link("assess", lambda i: {"customer_id": i.customer_id, "principal": i.principal, "months": i.months, "risk": risk, "emi": 1.0}, Assessment),
            Link("offer", lambda a: {"customer_id": a.customer_id, "emi": a.emi, "approved": True, "reason": "ok"}, Offer)]

def test_chain_passes_typed_data():
    out = run_chain(_links(), LoanRequest(customer_id="C1", principal=1000, months=12))
    assert isinstance(out[-1], Offer) and out[-1].approved

def test_chain_stops_at_contract_violation():
    with pytest.raises(ChainError, match=r"\[assess\]"):
        run_chain(_links(risk="banana"), LoanRequest(customer_id="C1", principal=1000, months=12))

def test_request_model_rejects_absurd_input():
    with pytest.raises(Exception): LoanRequest(customer_id="C1", principal=-5, months=12)

def test_saga_compensates_in_reverse():
    s = Saga().add("a", lambda: None, lambda: None).add("b", lambda: None, lambda: None).add("c", lambda: 1 / 0, lambda: None)
    assert s.run() is False and s.log[-2:] == ["undo:b", "undo:a"]


# ---------------- event queue ----------------
def test_queue_dedupes_and_acks(r):
    q = EventQueue(r); seen = []
    eid = q.publish("t", {"n": 1}); q.publish("t", {"n": 2}, event_id=eid)
    assert q.consume_once(lambda t, p: seen.append(p)) == {"ok": 1, "duplicate": 1, "busy": 0, "error": 0}
    assert seen == [{"n": 1}] and r.xpending(q.stream, q.group)["pending"] == 0

def test_failed_event_retried_then_dead_lettered(r):
    q = EventQueue(r, max_deliveries=3)
    def boom(t, p): raise RuntimeError("x")
    q.publish("t", {"n": 1})
    q.consume_once(boom)
    for _ in range(3): q.retry_pending(boom)
    assert len(q.dead_letters()) == 1 and r.xpending(q.stream, q.group)["pending"] == 0

def test_crashed_worker_event_is_recovered(r):
    q = EventQueue(r); q.publish("t", {"n": 1})
    r.xreadgroup(q.group, "dead-worker", {q.stream: ">"}, count=1)       # delivered, never acked (worker died)
    got = []
    assert q.retry_pending(lambda t, p: got.append(p), consumer="w2")["ok"] == 1 and got == [{"n": 1}]

def test_pubsub_loses_messages_sent_before_subscribe(r):
    assert pubsub_demo(r) == ["delivered"]

def test_async_redis_client():
    from redis_client import get_async_redis
    async def go():
        ar, _ = get_async_redis("redis://localhost:1/0")   # forces the fakeredis path unless something listens on port 1
        await ar.set("k", "v", ex=5)
        return await ar.get("k")
    assert asyncio.run(go()) == "v"


# ---------------- the FastAPI service ----------------
@pytest.fixture
def svc(r, db_path, core):
    app = create_app(r, db_path, core, chat_rate_per_min=3)
    return TestClient(app), app, {"X-API-Key": SERVICE_KEY}

def _chat(c, H, msg, user="u1"):
    return c.post("/chat", headers=H, json={"session_id": "s", "user_id": user, "message": msg})

def test_health_auth_and_validation(svc):
    c, _, H = svc
    assert c.get("/health").json() == {"status": "ok", "redis": True}
    assert _chat(c, {}, "hi").status_code == 401
    assert c.post("/chat", headers=H, json={"session_id": "s", "user_id": "u", "message": ""}).status_code == 422

def test_chat_uses_db_api_and_computation_tools(svc):
    c, _, H = svc
    assert _chat(c, H, "loans for C1").json()["steps"][0]["tool"] == "get_customer_loans"
    assert "150000" in _chat(c, H, "balance of ACC-1001").json()["answer"]
    assert "23536.74" in _chat(c, H, "emi please").json()["answer"]
    assert "404" in _chat(c, H, "balance of ACC-9", user="u2").json()["answer"]          # permanent API error -> observation

def test_chat_rate_limit_returns_429(svc):
    c, _, H = svc
    codes = [_chat(c, H, "emi", user="busy").status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3] == 429

def test_stream_endpoint_sends_step_then_final(svc):
    c, _, H = svc
    body = c.post("/chat/stream", headers=H, json={"session_id": "s", "user_id": "u9", "message": "emi"}).text
    assert body.index("event: step") < body.index("event: final")

def test_memory_facts_and_forget(svc):
    c, _, H = svc
    assert c.post("/memory/facts", headers=H, json={"user_id": "u", "key": "lang", "value": "Hindi"}).status_code == 201
    assert c.delete("/memory/u", headers=H).json() == {"deleted": 1}

def test_async_job_end_to_end(svc, r, db_path):
    c, app, H = svc
    job = c.post("/jobs", headers=H, json={"customer_id": "C1"})
    assert job.status_code == 202
    jid = job.json()["job_id"]
    assert c.get(f"/jobs/{jid}", headers=H).json()["status"] == "queued"
    app.state.queue.consume_once(make_worker_handler(r, db_path))
    done = c.get(f"/jobs/{jid}", headers=H).json()
    assert done["status"] == "done" and done["result"]["total_emi_paid"] == 47073.48
    assert c.get("/jobs/nope", headers=H).status_code == 404


# ---------------- redis patterns ----------------
def test_cache_aside_hits_second_time(r):
    from redis_patterns import cached_call
    n = {"c": 0}
    def comp(): n["c"] += 1; return {"v": 1}
    assert cached_call(r, "k", 60, comp) == ({"v": 1}, "miss") and cached_call(r, "k", 60, comp) == ({"v": 1}, "hit") and n["c"] == 1

def test_lock_exclusive_and_owner_only_release(r):
    from redis_patterns import Lock
    a, b = Lock(r, "x"), Lock(r, "x")
    assert a.acquire() and not b.acquire()
    assert b.release() is False and a.release() is True and b.acquire()

def test_daily_budget_counter(r):
    from redis_patterns import spend_budget
    assert spend_budget(r, "u", 600, 1000) and not spend_budget(r, "u", 600, 1000)

def test_sorted_set_idle_sessions(r):
    from redis_patterns import touch_session, expire_idle_sessions
    touch_session(r, "a"); r.zadd("sessions:active", {"old": time.time() - 999})
    assert expire_idle_sessions(r, 60) == 1 and r.zrange("sessions:active", 0, -1) == ["a"]


def test_worker_crash_mid_handler_is_not_lost(r):
    """Regression for a real bug: a 'processed' marker written BEFORE the work would make the retry skip lost work."""
    q = EventQueue(r, lease_s=60); eid = q.publish("t", {"n": 1})
    r.xreadgroup(q.group, "w-crashed", {q.stream: ">"}, count=1)          # delivered to w-crashed
    r.set(f"processing:{q.group}:{eid}", "1", ex=60)                       # w-crashed took the lease, then died
    done = []
    assert q.retry_pending(lambda t, p: done.append(p), consumer="w2")["busy"] == 1 and done == []   # lease still held: back off
    r.delete(f"processing:{q.group}:{eid}")                                # lease expired
    assert q.retry_pending(lambda t, p: done.append(p), consumer="w2")["ok"] == 1 and done == [{"n": 1}]
