"""Day 26 - Tool orchestration: the reliability layer BETWEEN the agent and its tools.

The model only proposes "call tool X with args Y". The orchestrator decides whether and how it really runs:
  validate -> approval gate -> rate limit -> circuit breaker -> idempotency -> timeout -> retry with backoff -> record.
State (rate counters, breaker, idempotency results) lives in Redis so that EVERY worker process shares it.
"""
from __future__ import annotations
import json
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutTimeout
from dataclasses import dataclass, field
from typing import Any, Callable


class TransientError(Exception):
    """Worth retrying (timeout, HTTP 503, connection reset)."""

class PermanentError(Exception):
    """Do NOT retry (bad input, 404, permission denied)."""

class ApprovalRequired(Exception):
    pass

class RateLimited(Exception):
    pass

class CircuitOpen(Exception):
    pass


@dataclass
class ToolSpec:
    name: str
    fn: Callable[..., Any]
    timeout_s: float = 5.0
    retries: int = 2                    # extra attempts after the first
    side_effect: bool = False           # writes/payments -> needs idempotency key + approval
    needs_approval: bool = False
    rate_limit_per_min: int = 60
    breaker_threshold: int = 3          # consecutive failures that open the circuit
    breaker_cooldown_s: int = 30


@dataclass
class CallRecord:
    tool: str
    status: str                         # ok | cached | failed
    attempts: int = 0
    detail: str = ""


class Orchestrator:
    def __init__(self, r, tools: list[ToolSpec], sleep: Callable[[float], None] = time.sleep, base_backoff: float = 0.2):
        self.r, self.tools, self.sleep, self.base = r, {t.name: t for t in tools}, sleep, base_backoff
        self.log: list[CallRecord] = []
        self._pool = ThreadPoolExecutor(max_workers=8)

    # ---------- individual guards ----------
    def _rate_check(self, t: ToolSpec) -> None:
        key = f"rl:{t.name}:{int(time.time() // 60)}"                  # fixed one-minute window
        n = self.r.incr(key)
        if n == 1:
            self.r.expire(key, 61)
        if n > t.rate_limit_per_min:
            raise RateLimited(f"{t.name}: more than {t.rate_limit_per_min} calls/minute")

    def _breaker_check(self, t: ToolSpec) -> None:
        if self.r.exists(f"cb:open:{t.name}"):
            raise CircuitOpen(f"{t.name}: circuit open, failing fast")

    def _breaker_record(self, t: ToolSpec, ok: bool) -> None:
        fails = f"cb:fails:{t.name}"
        if ok:
            self.r.delete(fails)
        elif self.r.incr(fails) >= t.breaker_threshold:
            self.r.set(f"cb:open:{t.name}", "1", ex=t.breaker_cooldown_s)   # open for a cooldown, then half-open automatically
            self.r.delete(fails)

    # ---------- the main entry point ----------
    def call(self, name: str, args: dict, *, idempotency_key: str | None = None, approved: bool = False) -> Any:
        if name not in self.tools:
            raise PermanentError(f"unknown tool {name}")
        t = self.tools[name]
        if t.needs_approval and not approved:
            raise ApprovalRequired(f"{name} needs human approval")
        if t.side_effect and not idempotency_key:
            raise PermanentError(f"{name} has side effects: an idempotency_key is required")
        self._rate_check(t)
        self._breaker_check(t)

        ikey = f"idem:{name}:{idempotency_key}" if idempotency_key else None
        if ikey:
            # claim the key atomically; whoever wins runs the tool, repeats get the stored result
            if not self.r.set(ikey, json.dumps({"state": "running"}), nx=True, ex=86400):
                stored = json.loads(self.r.get(ikey) or "{}")
                if stored.get("state") == "done":
                    self.log.append(CallRecord(name, "cached", 0, "idempotent replay"))
                    return stored["result"]
                raise TransientError(f"{name}: same request already in progress")

        attempts = 0
        last: Exception | None = None
        for attempt in range(t.retries + 1):
            attempts += 1
            try:
                future = self._pool.submit(t.fn, **args)
                result = future.result(timeout=t.timeout_s)             # per-call timeout
                self._breaker_record(t, True)
                if ikey:
                    self.r.set(ikey, json.dumps({"state": "done", "result": result}, default=str), ex=86400)
                self.log.append(CallRecord(name, "ok", attempts))
                return result
            except FutTimeout:
                last = TransientError(f"{name}: timed out after {t.timeout_s}s")
            except TransientError as e:
                last = e
            except PermanentError:
                self._release(ikey); raise                               # never retry bad input
            if attempt < t.retries:
                self.sleep(self.base * (2 ** attempt))                  # exponential backoff 0.2s, 0.4s, 0.8s ...
        self._breaker_record(t, False)
        self._release(ikey)                                             # allow a later retry with the same key
        self.log.append(CallRecord(name, "failed", attempts, str(last)))
        raise last  # type: ignore[misc]

    def _release(self, ikey: str | None) -> None:
        if ikey:
            self.r.delete(ikey)

    # ---------- parallel tool calls (the model asked for several at once) ----------
    def call_many(self, calls: list[tuple[str, dict]]) -> list[dict]:
        """Run independent calls concurrently; a failure in one never cancels the others. Result order = request order."""
        def one(c):
            try:
                return {"tool": c[0], "ok": True, "result": self.call(c[0], c[1])}
            except Exception as e:
                return {"tool": c[0], "ok": False, "error": f"{type(e).__name__}: {e}"}
        return list(self._pool.map(one, calls))
