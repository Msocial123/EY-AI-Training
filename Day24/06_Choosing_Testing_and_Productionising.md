# 06 - Choosing a Framework, Testing, and Productionising Agents

## What
Practical decisions around the frameworks: when to use plain code, LangChain `create_agent` or LangGraph; how to test agents that call non-deterministic models; and what changes between a demo and production.

## Why
The most expensive agent mistakes are architectural (wrong level of framework, no tests, no limits), not syntax. This guide turns the day's experiments into decisions.

## Real-time use case
The team must ship the bank assistant. Which layer? How do they know a prompt edit did not break it? What must be true before it touches real accounts?

## Choosing the layer
| Need | Use | Why |
|---|---|---|
| One model call, fixed steps | plain code or a simple workflow | no agent overhead |
| Standard tool-calling agent, guards via middleware | **LangChain `create_agent`** | least code; approvals, limits, todos, structured output built in |
| Custom control flow: plan/execute/replan, supervisor, branches, parallel fan-out, long pauses | **LangGraph** | explicit state and routing, durable checkpoints, interrupt/resume |
| Need to understand or debug the mechanics, or minimal dependencies | **from scratch** (guide 01) | transparent; ~100 lines |
Notes: `create_agent` is itself a LangGraph, so you can start with it and move to a custom graph later without changing tools. Frameworks do not make agents safer by themselves; the controls in guide 03 still have to be configured.

Same task in each layer (all in this repo, offline):
| Layer | Files | Lines of "loop" code you write |
|---|---|---|
| From scratch | `agent_core.py`, `01_...` | the whole loop (~60 lines) |
| LangChain | `03_langchain_agents.py` | none: `create_agent(model, tools, middleware=[...])` |
| LangGraph | `05_...`, `06_...` | nodes and edges only; framework runs the loop |

## Testing agents
| Level | What it proves | Example here |
|---|---|---|
| Unit: tools | pure logic is right | EMI = 23536.74; zero-rate EMI; negative inputs rejected; ledger never negative |
| Unit: validation and guards | bad arguments rejected, loops and budgets stop | `ToolRegistry` tests; `loop_detected`, `budget` |
| Plumbing with scripted models | dispatch, middleware, routing, approvals, retries work | `ScriptedChat`, `policy_brain`; the demos run in `pytest` (10 tests pass) |
| Behaviour with a real model | the model picks the right tools and refuses correctly | golden task set, repeated runs, pass **rates** (Day 20) |
| End-to-end trajectory checks | no unneeded or repeated calls, escalations rare | trace metrics: steps per task, tool errors, cost |
| Safety tests | injection and approval bypass attempts fail | adversarial tasks; assert `transfer_funds` never runs without approval |

Important honesty rule: scripted-model tests prove the **plumbing**, not that a real model will behave. Never present them as quality evidence.

Assertion patterns used in this repo:
```python
assert bt.ACCOUNTS["ACC-1001"] == 150_000.0      # nothing moved while paused for approval
assert r.status == "loop_detected" and len(r.steps) == 2
assert pay.get_state(cfg).next == ("approval",)   # graph is parked on the approval node
```

## Evaluating real agents (Day 20 methods)
- Task success against a golden set, with Wilson/bootstrap intervals; compare configurations with a paired test.
- Trajectory metrics: steps, tool calls, replans, escalations, cost, p95 latency.
- Log every run with prompt version, model, tool set and config; segment by version when quality shifts.
- Regression gate in CI on tool-level and scripted tests (cheap) plus a smaller real-model eval (expensive, scheduled).

## Production checklist
| Area | Requirement |
|---|---|
| Limits | `recursion_limit`/`max_steps`, tool-call and model-call limits, token and time budgets, per-user rate limits |
| Safety | approval for side effects, least-privilege tool sets, validation of arguments against business rules in code, injection defences |
| State | durable checkpointer (database-backed), retention policy, redaction of sensitive data in state and logs |
| Reliability | retries with backoff for transient errors, idempotency keys for writes, timeouts, fallbacks |
| Observability | per-step traces (inputs, tool calls, outputs, latency, tokens), run ids, config/prompt versions, dashboards and alerts |
| Cost | cap spend per run; cache repeated lookups; smaller model for easy steps |
| Change management | pin framework versions; run the demos/tests on upgrade; evaluate before changing a prompt or model |

Tooling mentioned for observability and deployment - **LangSmith tracing, LangGraph server/deployment, database checkpointers, Azure Monitor/Application Insights integration - were NOT run in this build.** Follow each product's current documentation and verify before the session.

## Azure and enterprise notes (patterns, not executed)
- Azure OpenAI and other providers plug in through provider packages and `init_chat_model`; authentication choices (keys vs Entra ID) are provider-specific - confirm in docs.
- Put secrets in Key Vault or environment variables, never in prompts, code or logs.
- Keep customer data out of traces unless redacted (Day 20 `redact()` pattern).

## Common mistakes
- Choosing LangGraph for a task a single call solves, or `create_agent` where you need custom branching.
- Shipping with only scripted tests and calling it "evaluated".
- No pinned versions (framework APIs changed within a year).
- Default recursion limit left in place on a tool-using agent.
- State and traces containing raw customer data.

## Quick check
1. When would you leave `create_agent` for LangGraph? *(custom control flow: replan loops, supervisors, branches, long pauses)*
2. What do scripted-model tests prove? *(plumbing, not model behaviour)*
3. Name three production limits. *(recursion/step limit, tool-call limit, token/time budget)*
