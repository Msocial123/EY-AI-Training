# 05 - LangGraph

## What
LangGraph models an agent (or any multi-step LLM workflow) as a **graph**: shared **state**, **nodes** (functions that read state and return updates), and **edges** (fixed or conditional) - including **cycles**, which is how planning loops are expressed. It adds **persistence** (checkpoints per `thread_id`), **human-in-the-loop** (`interrupt`), **streaming**, retries and parallel fan-out.

## Why
`create_agent` covers the standard tool-calling loop. When you need a *different* control flow (plan -> execute -> replan, supervisor with specialists, approval branches, parallel map-reduce) you draw it as a graph and get durable state, pausing and replay for free.

## Real-time use case
A transfer workflow: plan the steps, execute them one by one, **replan if a tool fails**, **pause for a human before moving money**, resume days later, and keep an audit trail of every step. That is `06_langgraph_plan_execute_replan.py`.

## Core concepts (executed - `code/04_langgraph_core_concepts.py`)

### State, reducers, nodes, edges
```python
class Counter(TypedDict):
    n: int                                   # no reducer -> each update OVERWRITES
    log: Annotated[list[str], operator.add]  # reducer -> updates are APPENDED

def step(s): return {"n": s["n"] + 1, "log": [f"step->{s['n'] + 1}"]}
def keep_going(s): return "step" if s["n"] < 3 else END

g = StateGraph(Counter)
g.add_node("step", step)
g.add_edge(START, "step")
g.add_conditional_edges("step", keep_going)      # a cycle = a loop
app = g.compile()
app.invoke({"n": 0, "log": []})                  # {'n': 3, 'log': ['step->1', 'step->2', 'step->3']}
```
For chat agents use `MessagesState` (one key, `messages`, with the `add_messages` reducer).

### Guards and control flow
| Feature | Syntax | Verified result |
|---|---|---|
| Recursion limit | `app.invoke(..., {"recursion_limit": 5})` | `GraphRecursionError: Recursion limit of 5 reached without hitting a stop condition` |
| Command (update + route) | `return Command(update={...}, goto="manual_review")` | amount 5,000 -> `['triage','auto']`; 90,000 -> `['triage','manual']` |
| Send (fan-out) | `add_conditional_edges(START, lambda s: [Send("work", {"item": i}) for i in s["items"]], ["work"])` | results `['A','C','FLAKY']` merged by reducer |
| Retry | `add_node("work", fn, retry_policy=RetryPolicy(max_attempts=3, initial_interval=0.01, retry_on=ConnectionError))` | flaky node ran 3 times, then succeeded |
| Streaming | `app.stream(inp, stream_mode="updates")` | `{'step': {'n': 1, ...}}` per node |
| Diagram | `app.get_graph().draw_mermaid()` | conditional edges drawn dotted (`step -.-> step`) |
**Default recursion limit:** verified empirically in langgraph 1.3.0 - an unbounded loop with no limit set stopped with `Recursion limit of 10007 reached`, i.e. about 10,000 steps (many tutorials and older docs say 25 - do not rely on that). A runaway agent can therefore burn thousands of model calls before the framework stops it: **always set `recursion_limit` explicitly** and add your own budgets.

### Persistence (checkpointers) and threads
```python
chat = c.compile(checkpointer=InMemorySaver())      # production: a database-backed checkpointer (not run here)
cfg = {"configurable": {"thread_id": "alice"}}
chat.invoke({"msgs": ["user: hi"]}, cfg)
chat.invoke({"msgs": ["user: again"]}, cfg)         # sees the earlier turn: "bot: I have seen 3 message(s)"
list(chat.get_state_history(cfg))                   # every super-step is a snapshot: inspect, audit, replay
```
A different `thread_id` starts fresh (thread `bob`: "seen 1 message(s)").

### Interrupt and resume (human in the loop)
```python
def approval(s):
    decision = interrupt({"question": f"Approve transfer of {s['amount']:,}?"})   # STOPS here, state is checkpointed
    return {"status": "sent" if decision == "yes" else "cancelled"}

paused = pay.invoke({"amount": 50_000, "status": "pending"}, cfg)     # paused["__interrupt__"][0].value -> the question
pay.get_state(cfg).next                                               # ('approval',)
pay.invoke(Command(resume="yes"), cfg)                                # continues from the checkpoint
```
Requires a checkpointer. **On resume the node re-executes from its first line** - do nothing irreversible before `interrupt()`.

## The ReAct graph by hand (`05_langgraph_react_with_memory.py`, executed)
```python
def agent(state: MessagesState): return {"messages": [model.bind_tools(tools).invoke(state["messages"])]}
builder = StateGraph(MessagesState)
builder.add_node("agent", agent)
builder.add_node("tools", ToolNode(tools, handle_tool_errors=True))
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", tools_condition)     # tool calls present -> "tools", else END
builder.add_edge("tools", "agent")                          # observe -> decide again: the loop
app = builder.compile(checkpointer=InMemorySaver())
```
Observed: edges `__start__ --> agent`, `agent -.-> tools`, `agent -.-> __end__`, `tools --> agent`; trace `Human, AI(tool_call), Tool, AI`; memory worked per `thread_id`; a failing tool produced a `ToolMessage(status="error")` instead of crashing. (The demo's "model" is a rule-based stand-in; replace `policy_brain(...)` with a real bound model.) Note `ToolNode` needs the graph runtime, so test it inside a one-node graph rather than calling it directly (a direct call raised "Missing required config key").

## Plan -> Execute -> Replan -> Approve (`06_langgraph_plan_execute_replan.py`, executed)
State: `task, plan, cursor, replans, last_error, results (append), log (append), answer`. Nodes: `plan`, `execute`, `replan`, `synthesize`, `cancelled`, `give_up`. Routing is done with `Command(goto=...)` inside nodes:
```
START -> plan -> execute -+-> execute (next step)
                          +-> replan -> execute  (on tool failure; max 2) | give_up
                          +-> [interrupt before transfer_funds] -> cancelled (rejected)
                          +-> synthesize -> END
```
Observed runs (planner is **scripted**; its first plan has a wrong argument name):
| Run | Log highlights | Outcome |
|---|---|---|
| Approve | planned -> `step 0 failed` -> replanned -> ran check_balance -> ran lookup_policy -> **paused** | balance 150,000 while paused; after `resume="yes"`, 100,000 and answer includes the IMPS limit |
| Reject | same until pause; `resume="no"` | balance stays 150,000; "Transfer cancelled by reviewer" |
| Audit | 9 checkpoints for the thread | full step history inspectable |
| Planner that never learns | replans reached 2 | `give_up`: "escalating to a human" |

## Subgraphs, supervisors and multi-agent (not run)
LangGraph also supports subgraphs, supervisor/worker designs and handoffs between agents. These were **not exercised in this build**; start from the official documentation, and prefer a single well-instrumented agent until you have evidence you need several.

## Common mistakes
- Forgetting the reducer, so a list key is overwritten each step.
- Relying on the default recursion limit (about 10,000 in langgraph 1.3.0, not 25 as older material says).
- `interrupt()` without a checkpointer, or after a side effect.
- Resuming with a different `thread_id`.
- Unbounded replan loops.
- Using `create_react_agent` imports from old tutorials (deprecated in favour of `langchain.agents.create_agent`).
- Calling `ToolNode` outside a graph.

## Quick check
1. What makes a LangGraph a *loop*? *(an edge or conditional edge back to an earlier node)*
2. What does a reducer like `operator.add` do? *(appends updates instead of overwriting)*
3. What do you need to pause and resume? *(a checkpointer, the same `thread_id`, `interrupt()` and `Command(resume=...)`)*
