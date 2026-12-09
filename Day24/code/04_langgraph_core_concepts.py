"""
Day 24 - Demo 4: LangGraph core concepts - state, nodes, edges, reducers, conditional loops, recursion limit,
Command routing, Send fan-out, retries, checkpoints (memory / time travel), interrupt + resume, streaming.
No model needed. Verified with langgraph 1.3.0.

    pip install langgraph
    python 04_langgraph_core_concepts.py
"""
import operator
from typing import Annotated, Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.errors import GraphRecursionError
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, RetryPolicy, Send, interrupt


# ---- 1) State + nodes + edges. A node is a function(state) -> partial update. State keys without a reducer are OVERWRITTEN.
class Counter(TypedDict):
    n: int
    log: Annotated[list[str], operator.add]     # reducer: updates are APPENDED instead of overwritten


def step(state: Counter) -> dict:
    return {"n": state["n"] + 1, "log": [f"step->{state['n'] + 1}"]}


def keep_going(state: Counter) -> Literal["step", "__end__"]:
    return "step" if state["n"] < 3 else END


g = StateGraph(Counter)
g.add_node("step", step)
g.add_edge(START, "step")
g.add_conditional_edges("step", keep_going)     # a CYCLE: this is how a planning loop is drawn
app = g.compile()
out = app.invoke({"n": 0, "log": []})
print("1) loop result:", out)
assert out == {"n": 3, "log": ["step->1", "step->2", "step->3"]}
edges = [l.strip() for l in app.get_graph().draw_mermaid().splitlines() if "->" in l]
print("   graph edges (Mermaid; paste draw_mermaid() output into any renderer):", edges)
assert any("-.->" in e for e in edges)           # dotted = conditional edge

# ---- 2) Recursion limit: the framework-level guard against runaway loops. The DEFAULT is very high (10007 in langgraph 1.3.0;
#         older docs say 25), so always set it explicitly.
runaway = StateGraph(Counter)
runaway.add_node("step", step); runaway.add_edge(START, "step"); runaway.add_edge("step", "step")
try:
    runaway.compile().invoke({"n": 0, "log": []}, {"recursion_limit": 5})
except GraphRecursionError as e:
    print("\n2) runaway loop stopped:", str(e).split(".")[0])
else:
    raise AssertionError("loop should have been stopped")


# ---- 3) Command: a node updates state AND chooses the next node
class Route(TypedDict):
    amount: int
    path: Annotated[list[str], operator.add]


def triage(s: Route) -> Command[Literal["auto_approve", "manual_review"]]:
    return Command(update={"path": ["triage"]}, goto="auto_approve" if s["amount"] <= 10_000 else "manual_review")


r = StateGraph(Route)
r.add_node("triage", triage); r.add_node("auto_approve", lambda s: {"path": ["auto"]}); r.add_node("manual_review", lambda s: {"path": ["manual"]})
r.add_edge(START, "triage"); r.add_edge("auto_approve", END); r.add_edge("manual_review", END)
route = r.compile()
print("\n3) Command routing:", route.invoke({"amount": 5_000, "path": []})["path"], route.invoke({"amount": 90_000, "path": []})["path"])
assert route.invoke({"amount": 5_000, "path": []})["path"] == ["triage", "auto"]
assert route.invoke({"amount": 90_000, "path": []})["path"] == ["triage", "manual"]


# ---- 4) Send: fan-out (map-reduce) - run one node once per item, in parallel, reducer merges the results
class Fan(TypedDict):
    items: list[str]
    results: Annotated[list[str], operator.add]


attempts = {"flaky": 0}


def work(s: dict) -> dict:
    if s["item"] == "flaky":                           # fails twice, succeeds on the 3rd attempt
        attempts["flaky"] += 1
        if attempts["flaky"] < 3:
            raise ConnectionError("temporary network blip")
    return {"results": [s["item"].upper()]}


f = StateGraph(Fan)
f.add_node("work", work, retry_policy=RetryPolicy(max_attempts=3, initial_interval=0.01, retry_on=ConnectionError))   # 5) per-node retries
f.add_conditional_edges(START, lambda s: [Send("work", {"item": i}) for i in s["items"]], ["work"])
f.add_edge("work", END)
res = f.compile().invoke({"items": ["a", "flaky", "c"], "results": []})
print("\n4) Send fan-out + 5) RetryPolicy:", sorted(res["results"]), "| flaky node ran", attempts["flaky"], "times")
assert sorted(res["results"]) == ["A", "C", "FLAKY"] and attempts["flaky"] == 3


# ---- 6) Checkpointer: persists state per thread_id -> memory across calls, resume, time travel
class Chat(TypedDict):
    msgs: Annotated[list[str], operator.add]


c = StateGraph(Chat)
c.add_node("reply", lambda s: {"msgs": [f"bot: I have seen {len(s['msgs'])} message(s)"]})
c.add_edge(START, "reply"); c.add_edge("reply", END)
chat = c.compile(checkpointer=InMemorySaver())          # production: a database-backed checkpointer, same API
t1, t2 = {"configurable": {"thread_id": "alice"}}, {"configurable": {"thread_id": "bob"}}
chat.invoke({"msgs": ["user: hi"]}, t1)
second = chat.invoke({"msgs": ["user: again"]}, t1)
other = chat.invoke({"msgs": ["user: hi"]}, t2)
print("\n6) thread alice, 2nd turn:", second["msgs"][-1], "| thread bob:", other["msgs"][-1])
assert second["msgs"][-1] == "bot: I have seen 3 message(s)" and other["msgs"][-1] == "bot: I have seen 1 message(s)"
history = list(chat.get_state_history(t1))
print("   checkpoints stored for alice:", len(history), "(each super-step is a snapshot you can inspect or replay)")
assert len(history) >= 4


# ---- 7) interrupt(): pause for a human, resume later with Command(resume=...)
class Pay(TypedDict):
    amount: int
    status: str


def approval(s: Pay) -> dict:
    decision = interrupt({"question": f"Approve transfer of {s['amount']:,}?"})     # execution STOPS here; state is checkpointed
    return {"status": "sent" if decision == "yes" else "cancelled"}


p = StateGraph(Pay); p.add_node("approval", approval); p.add_edge(START, "approval"); p.add_edge("approval", END)
pay = p.compile(checkpointer=InMemorySaver())
cfg = {"configurable": {"thread_id": "pay-1"}}
paused = pay.invoke({"amount": 50_000, "status": "pending"}, cfg)
print("\n7) paused with:", paused["__interrupt__"][0].value, "| next node:", pay.get_state(cfg).next)
assert pay.get_state(cfg).next == ("approval",)
done = pay.invoke(Command(resume="yes"), cfg)
print("   resumed ->", done["status"]); assert done["status"] == "sent"

# ---- 8) Streaming: watch each node's update as it happens
print("\n8) stream_mode='updates':")
for chunk in app.stream({"n": 0, "log": []}, stream_mode="updates"):
    print("  ", chunk)
print("\nOK")
