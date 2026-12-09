"""
Day 24 - Demo 6: Plan -> Execute -> (Replan) -> Approve -> Answer as a LangGraph, with a human approval gate before the
money-moving step. The PLANNER is SCRIPTED (its first plan has a deliberate argument bug so replanning is exercised);
the tools, routing, interrupt/resume and checkpointing are REAL LangGraph behaviour. Verified with langgraph 1.3.0.

    python 06_langgraph_plan_execute_replan.py
"""
import operator
from typing import Annotated, Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

import bank_tools as bt
from agent_core import Tool, ToolRegistry

REG = ToolRegistry([Tool("check_balance", bt.check_balance, "balance of an account"),
                    Tool("lookup_policy", bt.lookup_policy, "policy text by keyword"),
                    Tool("transfer_funds", bt.transfer_funds, "move money")])
SENSITIVE = {"transfer_funds"}          # tools with side effects: need a human decision first
MAX_REPLANS = 2

TASK = "Send 50,000 from ACC-1001 to ACC-2002 if the balance allows, and tell me the IMPS limit."


class State(TypedDict):
    task: str
    plan: list[dict]
    cursor: int
    replans: int
    last_error: str
    results: Annotated[list[str], operator.add]
    log: Annotated[list[str], operator.add]
    answer: str


# ---- planner: SCRIPTED. A real planner is an LLM call returning this same structure (use response_format / structured output).
def planner(task: str, last_error: str | None) -> list[dict]:
    if last_error is None:       # first attempt contains a bug: wrong argument name
        return [{"tool": "check_balance", "args": {"account": "ACC-1001"}},
                {"tool": "lookup_policy", "args": {"topic": "imps"}},
                {"tool": "transfer_funds", "args": {"from_account": "ACC-1001", "to_account": "ACC-2002", "amount": 50000}}]
    return [{"tool": "check_balance", "args": {"account_id": "ACC-1001"}},          # the replan has seen the error and fixed it
            {"tool": "lookup_policy", "args": {"topic": "imps"}},
            {"tool": "transfer_funds", "args": {"from_account": "ACC-1001", "to_account": "ACC-2002", "amount": 50000}}]


def plan_node(s: State) -> dict:
    return {"plan": planner(s["task"], None), "cursor": 0, "log": ["planned"]}


def replan_node(s: State) -> Command[Literal["execute", "give_up"]]:
    if s["replans"] >= MAX_REPLANS:
        return Command(update={"log": ["replan budget exhausted"]}, goto="give_up")
    return Command(update={"plan": planner(s["task"], s["last_error"]), "cursor": 0, "replans": s["replans"] + 1,
                           "results": [], "log": [f"replanned after: {s['last_error'][:40]}"]}, goto="execute")


def execute_node(s: State) -> Command[Literal["execute", "replan", "synthesize", "cancelled"]]:
    if s["cursor"] >= len(s["plan"]):
        return Command(goto="synthesize")
    step = s["plan"][s["cursor"]]
    if step["tool"] in SENSITIVE:
        # interrupt() PAUSES the graph and checkpoints state. On resume this node RE-RUNS FROM ITS START, so everything
        # above the interrupt must be idempotent (no side effects before the approval).
        decision = interrupt({"approve": f"{step['tool']}({step['args']})"})
        if decision != "yes":
            return Command(update={"log": ["human rejected the transfer"]}, goto="cancelled")
    try:
        out = str(REG.call(step["tool"], step["args"]))
    except Exception as e:
        return Command(update={"last_error": str(e), "log": [f"step {s['cursor']} failed"]}, goto="replan")
    return Command(update={"results": [out], "cursor": s["cursor"] + 1, "log": [f"ran {step['tool']}"]}, goto="execute")


def synthesize_node(s: State) -> dict:     # a real system asks an LLM to write this from s["results"]; kept rule-based and deterministic here
    return {"answer": " | ".join(s["results"]), "log": ["answered"]}


def cancelled_node(s: State) -> dict:
    return {"answer": "Transfer cancelled by reviewer. Information gathered: " + " | ".join(s["results"]), "log": ["cancelled"]}


def give_up_node(s: State) -> dict:
    return {"answer": "I could not complete this safely; escalating to a human.", "log": ["escalated"]}


g = StateGraph(State)
for name, fn in [("plan", plan_node), ("execute", execute_node), ("replan", replan_node),
                 ("synthesize", synthesize_node), ("cancelled", cancelled_node), ("give_up", give_up_node)]:
    g.add_node(name, fn)
g.add_edge(START, "plan"); g.add_edge("plan", "execute")
for end_node in ("synthesize", "cancelled", "give_up"):
    g.add_edge(end_node, END)
app = g.compile(checkpointer=InMemorySaver())      # Command(goto=...) in nodes defines the remaining edges


def start(thread: str):
    bt.reset_ledger()
    cfg = {"configurable": {"thread_id": thread}}
    first = app.invoke({"task": TASK, "plan": [], "cursor": 0, "replans": 0, "last_error": "", "results": [], "log": [], "answer": ""}, cfg)
    return cfg, first


# ---- Run 1: plan bug -> replan -> pause for approval -> approve -> money moves
cfg, paused = start("run-approve")
print("paused:", paused["__interrupt__"][0].value, "| log so far:", paused["log"])
assert paused["replans"] == 1 and "replanned" in paused["log"][-2] + paused["log"][-3] + paused["log"][-4]
assert bt.ACCOUNTS["ACC-1001"] == 150_000.0, "nothing may move before approval"
final = app.invoke(Command(resume="yes"), cfg)
print("approved ->", final["answer"])
print("log:", final["log"])
assert bt.ACCOUNTS["ACC-1001"] == 100_000.0 and "transferred 50,000" in final["answer"] and "5,00,000" in final["answer"]

# ---- Run 2: reviewer rejects -> no money moved, graceful answer
cfg, paused = start("run-reject")
final = app.invoke(Command(resume="no"), cfg)
print("\nrejected ->", final["answer"][:90])
assert bt.ACCOUNTS["ACC-1001"] == 150_000.0 and final["answer"].startswith("Transfer cancelled")

# ---- Run 3: the audit trail - every super-step is a checkpoint you can list, inspect, or fork from
snaps = list(app.get_state_history(cfg))
print(f"\naudit: {len(snaps)} checkpoints for thread run-reject; oldest->newest next-nodes:", [s.next for s in reversed(snaps)][:6], "...")
assert len(snaps) >= 6

# ---- Run 4: the replan budget stops a planner that never learns
planner_backup = planner
planner = lambda task, err: [{"tool": "check_balance", "args": {"account": "ACC-1001"}}]      # always buggy
cfg, out = start("run-giveup")
print("\nbroken planner ->", out["answer"], "| replans:", out["replans"])
assert out["answer"].startswith("I could not complete") and out["replans"] == MAX_REPLANS
planner = planner_backup
bt.reset_ledger()
print("OK")
