"""Day 26 - The agent as a FastAPI service (the 'middleware' picture, all in one place).

   client --HTTP--> FastAPI --> [auth, rate limit] --> memory (Redis short-term + SQLite long-term)
                                        |--> agent loop --> Orchestrator --> tools --> DB (read-only) / external API
                                        '--> /jobs --> Redis Stream --> worker --> result in Redis

The "model" here is `rule_policy_llm`: a deterministic stand-in that picks tools by keyword. It proves the PLUMBING
(auth, memory, tools, queue). It is not an LLM and does not reason. Swap it for a real model client in production.
"""
from __future__ import annotations
import json
import re
import uuid
from typing import Callable

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

import bank_db
import bank_tools as bt
from agent_core import Tool, ToolRegistry, run_agent
from api_tools import BankApiTool
from event_queue import EventQueue
from memory import LongTermMemory, ShortTermMemory, build_context
from tool_orchestration import Orchestrator, ToolSpec

SERVICE_KEY = "svc-key-456"      # training value only; use a secret manager / Entra ID / OAuth in real services


# ------------------------------------------------------------------ stand-in "model" ----------------------------
def rule_policy_llm(messages: list[dict]) -> dict:
    task = messages[1]["content"]
    question = task.split("User:")[-1]
    obs = [m["content"] for m in messages if m["role"] == "user" and m["content"].startswith("Observation:")]
    if obs:                                                            # a tool already answered -> finish
        return {"thought": "I have the data.", "action": "final", "answer": obs[-1].removeprefix("Observation: ")}
    q = question.lower()
    cust = re.search(r"\bC\d+\b", question); acc = re.search(r"\bACC-\d+\b", question)
    if "loan" in q and cust:
        return {"thought": "list loans from the database", "action": "get_customer_loans", "args": {"customer_id": cust.group()}}
    if "transaction" in q and cust:
        return {"thought": "recent transactions", "action": "recent_transactions", "args": {"customer_id": cust.group(), "limit": 3}}
    if "balance" in q and acc:
        return {"thought": "ask the core banking API", "action": "account_balance", "args": {"account_id": acc.group()}}
    if "rate" in q:
        product = "home" if "home" in q else "personal"
        return {"thought": "ask the core banking API", "action": "product_rate", "args": {"product": product}}
    if "emi" in q:
        return {"thought": "compute", "action": "calculate_emi", "args": {"principal": 500000.0, "annual_rate_pct": 12.0, "months": 24}}
    return {"thought": "out of scope", "action": "final", "answer": "I can help with loans, transactions, balances, rates and EMI."}


# ------------------------------------------------------------------ schemas ----------------------------------------
class ChatIn(BaseModel):
    session_id: str = Field(min_length=1, max_length=64)
    user_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)

class FactIn(BaseModel):
    user_id: str
    key: str = Field(max_length=64)
    value: str = Field(max_length=500)

class JobIn(BaseModel):
    customer_id: str


# ------------------------------------------------------------------ the app ----------------------------------------
def build_tools(db_path: str, api: BankApiTool, orch: Orchestrator) -> ToolRegistry:
    def db(fn):
        def inner(**kw):
            con = bank_db.connect_readonly(db_path)
            try:
                return fn(con, **kw)
            finally:
                con.close()
        return inner
    impl = {
        "get_customer_loans": db(bank_db.get_customer_loans),
        "recent_transactions": db(bank_db.recent_transactions),
        "account_balance": api.account_balance,
        "product_rate": api.product_rate,
        "calculate_emi": bt.calculate_emi,
    }
    def make(name, doc):
        def tool_fn(**args):
            return json.dumps(orch.call(name, args), default=str)
        return Tool(name, tool_fn, doc)
    reg = ToolRegistry([make("get_customer_loans", "loans of a customer id like C1"),
                        make("recent_transactions", "recent transactions of a customer"),
                        make("account_balance", "balance of an account id like ACC-1001 (external API)"),
                        make("product_rate", "interest rate of a product (external API)"),
                        make("calculate_emi", "EMI for principal, annual_rate_pct, months")])
    orch.tools.update({s.name: s for s in [ToolSpec(n, impl[n], timeout_s=3.0, retries=2) for n in impl]})
    return reg


class _FreeRegistry(ToolRegistry):
    """Registry whose tools accept arbitrary keyword args (validated by the orchestrator / the real function)."""
    def call(self, name, args):
        from agent_core import ToolError
        if name not in self.tools:
            raise ToolError(f"unknown tool '{name}'. Available: {sorted(self.tools)}")
        try:
            return self.tools[name].fn(**args)
        except Exception as e:
            raise ToolError(f"{name} failed: {type(e).__name__}: {e}") from e


def create_app(r, db_path: str, core_client, *, llm: Callable = rule_policy_llm, chat_rate_per_min: int = 10) -> FastAPI:
    app = FastAPI(title="Agent Service")
    orch = Orchestrator(r, [], sleep=lambda s: None)            # no real sleeping inside a request path in the demo
    base = build_tools(db_path, BankApiTool(core_client), orch)
    registry = _FreeRegistry(list(base.tools.values()))
    long_mem = LongTermMemory(":memory:")
    queue = EventQueue(r, stream="events:agent")
    app.state.orch, app.state.long_mem, app.state.queue = orch, long_mem, queue

    def require_key(x_api_key: str = Header(default="")):
        if x_api_key != SERVICE_KEY:
            raise HTTPException(status_code=401, detail="missing or wrong API key")

    def rate_limit(body: ChatIn):
        import time
        key = f"rl:chat:{body.user_id}:{int(time.time() // 60)}"
        n = r.incr(key)
        if n == 1:
            r.expire(key, 61)
        if n > chat_rate_per_min:
            raise HTTPException(status_code=429, detail="too many requests", headers={"Retry-After": "60"})

    @app.get("/health")
    def health():
        try:
            return {"status": "ok", "redis": bool(r.ping())}
        except Exception:
            raise HTTPException(status_code=503, detail="redis unavailable")

    def _run(body: ChatIn):
        short = ShortTermMemory(r, body.session_id, max_messages=6)
        ctx = build_context(short, long_mem, body.user_id, body.message)
        task = f"{ctx}\nUser: {body.message}" if ctx else f"User: {body.message}"
        result = run_agent(llm, registry, task, max_steps=4)
        short.add("user", body.message)
        short.add("assistant", result.answer or result.status)
        return result

    @app.post("/chat", dependencies=[Depends(require_key), Depends(rate_limit)])
    def chat(body: ChatIn):
        res = _run(body)
        return {"status": res.status, "answer": res.answer,
                "steps": [{"tool": s.action, "args": s.args, "observation": s.observation[:200]} for s in res.steps]}

    @app.post("/chat/stream", dependencies=[Depends(require_key), Depends(rate_limit)])
    def chat_stream(body: ChatIn):
        """Server-Sent Events: one event per tool step, then the final answer."""
        def gen():
            res = _run(body)
            for s in res.steps:
                yield f"event: step\ndata: {json.dumps({'tool': s.action, 'observation': s.observation[:120]})}\n\n"
            yield f"event: final\ndata: {json.dumps({'status': res.status, 'answer': res.answer})}\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")

    @app.post("/memory/facts", dependencies=[Depends(require_key)], status_code=201)
    def add_fact(f: FactIn):
        return {"stored": long_mem.remember(f.user_id, f.key, f.value, source="stated")}

    @app.delete("/memory/{user_id}", dependencies=[Depends(require_key)])
    def forget(user_id: str):
        return {"deleted": long_mem.forget(user_id)}

    @app.post("/jobs", status_code=202, dependencies=[Depends(require_key)])
    def create_job(j: JobIn):
        job_id = str(uuid.uuid4())
        r.hset(f"job:{job_id}", mapping={"status": "queued", "customer_id": j.customer_id})
        queue.publish("statement.requested", {"job_id": job_id, "customer_id": j.customer_id}, event_id=job_id)
        return {"job_id": job_id, "status": "queued"}

    @app.get("/jobs/{job_id}", dependencies=[Depends(require_key)])
    def job_status(job_id: str):
        data = r.hgetall(f"job:{job_id}")
        if not data:
            raise HTTPException(status_code=404, detail="unknown job")
        if "result" in data:
            data["result"] = json.loads(data["result"])
        return data

    return app


# ------------------------------------------------------------------ worker side ------------------------------------
def make_worker_handler(r, db_path: str) -> Callable[[str, dict], None]:
    """What a worker process runs for each event. Writes progress + result into the job hash."""
    def handler(event_type: str, payload: dict) -> None:
        if event_type != "statement.requested":
            raise ValueError(f"unknown event type {event_type}")
        key = f"job:{payload['job_id']}"
        r.hset(key, "status", "running")
        con = bank_db.connect_readonly(db_path)
        try:
            loans = bank_db.get_customer_loans(con, payload["customer_id"])
            txns = bank_db.recent_transactions(con, payload["customer_id"], 50)
        finally:
            con.close()
        result = {"customer_id": payload["customer_id"], "active_loans": sum(1 for l in loans if l["status"] == "active"),
                  "total_emi_paid": round(sum(t["amount"] for t in txns if t["kind"] == "emi"), 2)}
        r.hset(key, mapping={"status": "done", "result": json.dumps(result)})
    return handler
