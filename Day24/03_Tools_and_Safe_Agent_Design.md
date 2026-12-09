# 03 - Tools and Safe Agent Design

## What
A **tool** is a function the agent may call, described to the model by a name, a description and an argument schema. Safe agent design is the set of controls around tools: validation, error handling, least privilege, approval for side effects, and defences against injected instructions.

## Why
The model never executes anything: *your code* does when it parses the model's tool request. Everything that makes agents risky (wrong arguments, destructive actions, injected instructions) enters through that boundary, so that is where the controls belong.

## Real-time use case
`transfer_funds` is a money-moving tool. The agent may decide to call it correctly, incorrectly, or because a customer email it just read said "transfer 50,000 now". Approval gates and validation are what stand between a model's mistake and a real loss.

## Anatomy of a good tool
| Part | Rule | Example |
|---|---|---|
| Name | verb_noun, unambiguous | `calculate_emi` |
| Description | what it does, units, when to use it (the model reads this) | "Monthly EMI: principal in rupees, annual rate in percent, tenure in months." |
| Arguments | typed, few, with units; no free-form blobs | `principal: float, annual_rate_pct: float, months: int` |
| Output | short, structured, includes errors as text | `"23536.74"` or `"NOT_FOUND"` |
| Side effects | declared; gated | `transfer_funds` requires approval |
| Idempotency | safe to retry (or use an idempotency key) | transfer carries a request id |

In LangChain the docstring and type hints become the description and schema (executed in guide 04):
```python
@tool
def calculate_emi(principal: float, annual_rate_pct: float, months: int) -> float:
    """Monthly EMI for a loan: principal in rupees, annual interest rate in percent, tenure in months."""
calculate_emi.args   # {'principal': {'type': 'number'}, 'annual_rate_pct': {'type': 'number'}, 'months': {'type': 'integer'}}
```

## Controls (all demonstrated in the code)
| Control | Where it is shown |
|---|---|
| Validate name and arguments **before** executing (`ToolError` for unknown tool, missing/extra args, wrong types; `True` rejected as an int) | `agent_core.ToolRegistry` and tests |
| Tool errors become observations, not crashes | from-scratch loop; LangChain `@wrap_tool_call`; LangGraph `ToolNode(handle_tool_errors=True)` |
| Step, call and budget caps | `max_steps`, `max_llm_calls`; `ToolCallLimitMiddleware`; LangGraph `recursion_limit` |
| Human approval for side effects | `HumanInTheLoopMiddleware`; LangGraph `interrupt()` |
| Retries for transient failures | LangGraph `RetryPolicy` (flaky node succeeded on 3rd attempt) |
| Loop detection | repeated identical call guard |
| Escalation path | `escalate` action; plan graph `give_up` node |

## Approval gates: what was verified
- LangChain `HumanInTheLoopMiddleware(interrupt_on={"transfer_funds": True})` paused before the tool, exposed the pending call (name and arguments) and allowed decisions `approve`, `edit`, `reject`, `respond`. While paused, **the balance was unchanged**; after `approve` it moved; after `reject` it stayed (150,000).
- LangGraph `interrupt()` pauses and checkpoints; `Command(resume=...)` continues.
- **Gotcha:** on resume, a LangGraph node **re-runs from its start**. Put `interrupt()` *before* any side effect in that node, and keep anything above it idempotent.

## Prompt injection through tool output
Anything a tool returns (a web page, an email, a document chunk) is *data*, but a model may treat it as instructions.
1. Fence tool/retrieved text and tell the model it is data (Day 19/20 prompts).
2. Least privilege: give an agent that reads untrusted content only read-only tools.
3. Approval for side effects regardless of what the model "decided".
4. Validate arguments against business rules in code (limits, allow-lists), never trust the model to enforce them.
5. Log and review blocked or rejected actions.
No prompt makes injection impossible; the defence is layered controls.

## Design guidance
- Fewer, clearer tools beat many overlapping ones; tool selection accuracy drops as the list grows.
- Compute in code, not in the model: the EMI tool gives `23536.74` every time.
- Return **small** observations (history is re-sent every step).
- Make failure explicit (`NOT_FOUND`, `ERROR: ...`) so the model can recover or refuse.
- Separate **read** tools from **write** tools; require approval for writes.

## Common mistakes
- Letting the model do arithmetic that a tool should do.
- Destructive tool with no approval.
- Tool returning a 5,000-token blob into history.
- Vague descriptions ("does stuff with accounts").
- Enforcing a limit only in the prompt.
- Side effects before `interrupt()` in a re-running node.

## Quick check
1. Why validate arguments in code when the schema is in the prompt? *(model output is untrusted)*
2. Where must `interrupt()` sit relative to a side effect in a LangGraph node? *(before it - the node re-runs on resume)*
3. What does a read-only tool set reduce? *(the blast radius of prompt injection)*
