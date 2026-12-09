# 04 - LangChain (1.x)

## What
LangChain is a Python (and JS) framework of building blocks for LLM applications: a unified **chat-model interface**, **messages**, **tools**, **structured output**, and in 1.x a single high-level **`create_agent`** that runs the tool-calling loop for you. Agents are built on LangGraph underneath, so a `create_agent` result is a compiled LangGraph you can invoke, stream, checkpoint and interrupt.

Packages: `langchain-core` (messages, tools, base classes), `langchain` (agents, middleware, `init_chat_model`), provider packages (`langchain-anthropic`, `langchain-openai`, ...), `langgraph`.

## Why
- One interface across model providers (swap a model by changing a string).
- Less boilerplate for the standard tool-calling agent, with **middleware** hooks for the production concerns (limits, approvals, retries, summarisation, PII handling).
- Large ecosystem of integrations.
Trade-off: abstractions can hide what is sent to the model; keep the from-scratch loop (guide 01) in mind to debug.

## Real-time use case
The bank assistant needs tools, a call cap, human approval for transfers and a typed final answer. With `create_agent` that is one call with three middleware entries instead of a hand-written loop.

## Version warning (verified in this build)
| Old habit | In langchain 1.5.3 |
|---|---|
| `from langgraph.prebuilt import create_react_agent` | still imports but prints that it **moved to `langchain.agents`** |
| `from langchain.agents import AgentExecutor` | **ImportError**; exists in the separate `langchain-classic` package |
| `from langchain.chains import LLMChain` | **ImportError**; exists in `langchain-classic` |
| `initialize_agent(...)` style tutorials | legacy; use `create_agent` |
Pin versions and re-run the demos when upgrading.

## Syntax and examples (executed offline with a scripted model - `code/03_langchain_agents.py`)

### Tools
```python
from langchain.tools import tool

@tool
def lookup_policy(topic: str) -> str:
    """Find bank policy text by a topic keyword such as rtgs, imps, foreclosure, dormant or card."""
    return bt.lookup_policy(topic)

calculate_emi.invoke({"principal": 500000, "annual_rate_pct": 12, "months": 24})   # 23536.74 - tools are directly callable
```
### The agent
```python
from langchain.agents import create_agent
from langchain_core.messages import HumanMessage

agent = create_agent(model, [lookup_policy, calculate_emi], system_prompt="You are a careful bank assistant.")
result = agent.invoke({"messages": [HumanMessage("EMI for 5,00,000 at 12% for 24 months?")]})
# result["messages"]: HumanMessage, AIMessage(tool_calls=[calculate_emi...]), ToolMessage("23536.74"), AIMessage("Your EMI is ...")
```
Signature verified: `create_agent(model, tools=None, *, system_prompt=None, middleware=(), response_format=None, state_schema=None, context_schema=None, checkpointer=None, store=None, interrupt_before=None, interrupt_after=None, debug=False, name=None, cache=None, ...)`. `model` may be a `"provider:model"` string or a chat-model object.

### Real models
```python
from langchain.chat_models import init_chat_model
model = init_chat_model("<provider>:<model-name>", temperature=0)   # needs the provider package + API key; NOT run in this build
```
`code/07_live_model_example.py` shows the full live version (compile- and import-checked only).

### Middleware (all executed)
| Middleware | What it does | Result observed |
|---|---|---|
| `ToolCallLimitMiddleware(run_limit=2, exit_behavior="end")` | stops runaway tool use | run ended with "Tool call limit reached: run limit exceeded (3/2 calls)." |
| `@wrap_tool_call` | wrap every tool execution; here converts exceptions to a `ToolMessage` | model received `Tool error: backend down...` and answered gracefully |
| `HumanInTheLoopMiddleware(interrupt_on={"transfer_funds": True})` | pause before the tool; needs `checkpointer=` | approve -> balance 100,000; reject -> stays 150,000 |
| `TodoListMiddleware()` | adds a `write_todos` tool; plan stored in `result["todos"]` | `['in_progress', 'pending']` |
| `response_format=PolicyAnswer` (Pydantic) | typed final answer | `result["structured_response"] == PolicyAnswer(amount=200000, source="fund_transfer_limits.md")` |

Also available in this version (names confirmed in the package, **not exercised here**): `ModelCallLimitMiddleware`, `SummarizationMiddleware`, `ModelRetryMiddleware`, `ToolRetryMiddleware`, `ModelFallbackMiddleware`, `PIIMiddleware`, `ContextEditingMiddleware`, `LLMToolSelectorMiddleware`. Check each one's docs before using; parameters differ.

### Human approval flow
```python
agent = create_agent(model, [transfer_funds], checkpointer=InMemorySaver(),
                     middleware=[HumanInTheLoopMiddleware(interrupt_on={"transfer_funds": True})])
cfg = {"configurable": {"thread_id": "approval-1"}}
r = agent.invoke({"messages": [HumanMessage("send 50000 to ACC-2002")]}, cfg)
r["__interrupt__"][0].value["action_requests"][0]      # {'name': 'transfer_funds', 'args': {...}, 'description': ...}
agent.invoke(Command(resume={"decisions": [{"type": "approve"}]}), cfg)                       # or
agent.invoke(Command(resume={"decisions": [{"type": "reject", "message": "Over limit."}]}), cfg)
```
Same `thread_id` is required to resume. Use a durable checkpointer in production.

### Messages
`HumanMessage`, `AIMessage` (may carry `tool_calls`), `ToolMessage` (carries `tool_call_id`, `status`), `SystemMessage`. The agent state is `{"messages": [...]}` and the reducer appends.

## Testing without a model
`scripted_chat.py` provides `ScriptedChat` (replays `AIMessage`s, `bind_tools` is a no-op). It proves the **plumbing** (tool dispatch, middleware, approvals), not model quality. Use a real model plus the Day 20 golden set to evaluate behaviour.

## Common mistakes
- Following pre-1.0 tutorials (`AgentExecutor`, `initialize_agent`).
- Human-in-the-loop without a checkpointer.
- Using a different `thread_id` when resuming.
- Treating `create_agent` as a black box and never inspecting the message trace.
- Tools with vague docstrings (the docstring *is* the prompt for that tool).
- No call limits on an agent with tools that cost money.

## Quick check
1. What does `create_agent` return? *(a compiled LangGraph; invoke with `{"messages": [...]}`)*
2. What must you pass to enable approval pauses? *(`HumanInTheLoopMiddleware` and a `checkpointer`)*
3. Where did `AgentExecutor` go? *(the separate `langchain-classic` package)*
