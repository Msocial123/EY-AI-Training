"""Day 25 - Multi-agent coordination patterns FROM SCRATCH (no framework, no LLM).

Each "agent" is a plain object with a name and a `act(task, state)` function. In production `act` would call
an LLM; here it is deterministic so every pattern can be tested. What we are teaching is the COORDINATION
logic: who talks to whom, who decides, how state is shared and how loops are stopped.
"""
from __future__ import annotations
import asyncio
from dataclasses import dataclass, field
from typing import Callable
import bank_tools as bt


@dataclass
class Agent:
    name: str
    act: Callable[[str, dict], str]          # (task, shared_state) -> result text
    calls: int = 0

    def run(self, task: str, state: dict | None = None) -> str:
        self.calls += 1
        return self.act(task, state if state is not None else {})


# ---------- specialist workers (deterministic stand-ins for LLM agents) ----------
def _policy(task, state):
    return bt.lookup_policy(task)

def _loan(task, state):
    return f"EMI={bt.calculate_emi(500000, 12, 24)}"

def _account(task, state):
    return f"balance={bt.check_balance('ACC-1001')}"

policy_agent = Agent("policy", _policy)
loan_agent = Agent("loan", _loan)
account_agent = Agent("account", _account)


# ---------- 1. SUPERVISOR / ORCHESTRATOR-WORKER ----------
def supervisor(task: str, workers: dict[str, Agent], max_steps: int = 5) -> dict:
    """The supervisor decides which worker runs next and when to stop. Workers never talk to each other.
    Routing here is keyword-based; in production the supervisor is an LLM that returns a worker name."""
    plan = []
    t = task.lower()
    if "emi" in t or "loan" in t: plan.append("loan")
    if "policy" in t or "rtgs" in t or "foreclos" in t: plan.append("policy")
    if "balance" in t: plan.append("account")
    trace, results = [], {}
    for step, name in enumerate(plan[:max_steps]):          # budget guard: never exceed max_steps
        results[name] = workers[name].run(task)
        trace.append((step, name, results[name]))
    return {"results": results, "trace": trace}


# ---------- 2. HANDOFF / ROUTING (control transfers; the receiver owns the conversation) ----------
def handoff(task: str, agents: dict[str, Callable[[str], tuple[str, str | None]]], start: str, max_hops: int = 4):
    """Each agent returns (reply, next_agent). next_agent=None means the conversation ends with this reply.
    max_hops stops ping-pong loops (A hands to B, B hands back to A ...)."""
    current, path = start, []
    for _ in range(max_hops):
        reply, nxt = agents[current](task)
        path.append(current)
        if nxt is None:
            return reply, path
        current = nxt
    raise RuntimeError(f"handoff exceeded {max_hops} hops: {path}")


# ---------- 3. SEQUENTIAL PIPELINE ----------
def pipeline(task: str, stages: list[Agent]) -> list[str]:
    """Output of stage N becomes input of stage N+1. Simple, predictable, easy to debug."""
    outputs, current = [], task
    for st in stages:
        current = st.run(current)
        outputs.append(current)
    return outputs


# ---------- 4. CONCURRENT FAN-OUT / FAN-IN ----------
async def fan_out_fan_in(task: str, agents: list[Agent], aggregate: Callable[[dict], str], timeout: float = 2.0):
    """Run independent agents in parallel, then aggregate. Failures of one branch must not kill the others."""
    async def one(a: Agent):
        try:
            return a.name, await asyncio.wait_for(asyncio.to_thread(a.run, task), timeout)
        except Exception as e:                               # isolate failure per branch
            return a.name, f"ERROR({type(e).__name__})"
    pairs = await asyncio.gather(*(one(a) for a in agents))
    return aggregate(dict(pairs))


# ---------- 5. GROUP CHAT / MAKER-CHECKER LOOP ----------
def maker_checker(task: str, maker: Callable[[str, str | None], str], checker: Callable[[str], str | None], max_rounds: int = 3):
    """maker drafts, checker returns None (approve) or a critique. Bounded by max_rounds."""
    feedback, history = None, []
    for r in range(1, max_rounds + 1):
        draft = maker(task, feedback)
        feedback = checker(draft)
        history.append((r, draft, feedback))
        if feedback is None:
            return draft, history
    return None, history                                      # not approved within budget -> escalate to a human


# ---------- 6. SHARED STATE / BLACKBOARD ----------
@dataclass
class Blackboard:
    """Agents do not message each other; they read and write one shared dict. Every write is logged."""
    data: dict = field(default_factory=dict)
    log: list = field(default_factory=list)

    def write(self, agent: str, key: str, value):
        if key in self.data and self.data[key] != value:
            self.log.append((agent, key, "OVERWRITE"))        # surface conflicts instead of hiding them
        else:
            self.log.append((agent, key, "WRITE"))
        self.data[key] = value

    def read(self, key, default=None):
        return self.data.get(key, default)


# ---------- 7. AGENT AS A TOOL (the parent keeps control; the child is just a function) ----------
def as_tool(agent: Agent) -> Callable[[str], str]:
    def tool(request: str) -> str:
        return agent.run(request)
    tool.__name__ = f"ask_{agent.name}"
    return tool


if __name__ == "__main__":
    print("supervisor:", supervisor("Give EMI and the RTGS policy", {"loan": loan_agent, "policy": policy_agent, "account": account_agent})["results"])
    agents = {
        "triage": lambda t: ("routing to loan desk", "loan_desk") if "loan" in t else ("triage handled it", None),
        "loan_desk": lambda t: ("EMI is 23536.74", None),
    }
    print("handoff:", handoff("I want a loan", agents, "triage"))
    print("pipeline:", pipeline("rtgs", [policy_agent, Agent("summariser", lambda t, s: f"SUMMARY: {t[:30]}")]))
    print("fan-out:", asyncio.run(fan_out_fan_in("rtgs", [policy_agent, loan_agent, account_agent], lambda d: " | ".join(f"{k}:{v[:18]}" for k, v in d.items()))))
    mk = lambda t, fb: "RTGS min 2 lakh" if fb is None else "RTGS min 2,00,000 rupees, no maximum"
    ck = lambda d: None if "no maximum" in d else "mention that there is no maximum"
    print("maker-checker:", maker_checker("explain rtgs", mk, ck)[0])
    bb = Blackboard(); bb.write("loan", "emi", 23536.74); bb.write("risk", "emi", 1.0); print("blackboard log:", bb.log)
    print("as_tool:", as_tool(policy_agent)("imps")[:40])
