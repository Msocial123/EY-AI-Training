# 01 - Agent Lifecycle

## What
An **agent** is a program in which a model decides, step by step, which action to take next (call a tool, ask a human, or answer), observes the result, and repeats until a stop condition. A plain LLM call answers once; a **workflow** follows a fixed path you coded; an **agent** chooses its own path.

| | Chatbot / single call | Workflow (chain) | Agent |
|---|---|---|---|
| Who picks the next step? | n/a | Your code | The model, each iteration |
| Tools | none | fixed order | chosen dynamically |
| Predictability | high | high | lower |
| Cost / latency | 1 call | N fixed calls | variable, bounded by your guards |
| Use when | Q&A, drafting | steps known in advance | steps depend on intermediate results |

Default rule: use the **simplest** thing that works. Many "agent" problems are better as a workflow.

## The lifecycle of one run
```
 receive task
     |
     v
 [ PLAN / DECIDE ]  model reads: system prompt + tool list + history  -> next action
     |
     v
 [ ACT ]            validate arguments -> run tool (or ask a human)
     |
     v
 [ OBSERVE ]        result OR error appended to history
     |
     v
 [ CHECK STOP ]  final answer? escalate? max steps? loop? budget? ---no---> back to PLAN
     |yes
     v
 finish: return answer + trace (log, evaluate, learn)
```
The history (messages) **is** the agent's working memory. It grows every step, and the whole thing is re-sent to the model each time - cost grows with steps.

## Why it matters
Agents fail in ways chatbots cannot: loops, runaway cost, calling a destructive tool, acting on injected instructions in a web page. The lifecycle is where you put controls: validation before **ACT**, error-as-observation after **ACT**, and explicit **STOP** conditions.

## Real-time use case
A bank operations assistant must answer "EMI for 5,00,000 at 12% for 24 months, and is early foreclosure penalised on a floating loan?". It has to call a calculator (never do arithmetic itself), look up policy (and say "not found" if absent), and only transfer money after a human approves.

## Syntax: the loop from scratch (executed - `code/agent_core.py`)
```python
def run_agent(llm, registry, task, *, max_steps=6, max_repeats=2, max_llm_calls=None):
    messages = [system_prompt_with_tools, {"role": "user", "content": task}]
    for i in range(1, max_steps + 1):
        decision = llm(messages)                           # PLAN: {"thought","action","args"} or {"action":"final","answer":...}
        if decision["action"] == "final":    return RunResult("final", decision["answer"], ...)
        if decision["action"] == "escalate": return RunResult("escalated", ...)
        sig = f"{decision['action']}:{json.dumps(decision['args'], sort_keys=True)}"
        seen[sig] = seen.get(sig, 0) + 1
        if seen[sig] > max_repeats:          return RunResult("loop_detected", ...)     # same call again and again
        try:    obs = str(registry.call(decision["action"], decision["args"]))           # ACT (validates first)
        except ToolError as e: obs = f"ERROR: {e}"                                        # OBSERVE failures too
        messages += [{"role": "assistant", "content": json.dumps(decision)},
                     {"role": "user", "content": f"Observation: {obs}"}]
    return RunResult("max_steps", None, ...)
```
`ToolRegistry.call` checks the tool exists, arguments match, and types are right **before** executing anything (a model's output is untrusted input).

### Scenarios executed in `01_agent_loop_from_scratch.py` (scripted model)
| Scenario | What happens | Final status |
|---|---|---|
| A. Happy path | lookup_policy -> final | `final`, 2 LLM calls, observation shown to model on call 2 |
| B. Wrong argument type | `ERROR: argument principal must be float, got str` -> model retries correctly -> EMI `23536.74` | `final` |
| C. Unknown tool `delete_database` | error lists valid tools; model escalates | `escalated` |
| D. Same call repeated | stopped after 2 identical steps | `loop_detected` |
| E. Never finishes | stopped at 4 steps | `max_steps` |
| F. Cost cap | stopped at 3 LLM calls | `budget` |
| G. Unguarded `transfer_funds` | money moved immediately (150,000 -> 100,000) | motivates approval gates (guides 03-05) |

## Memory in agents
| Kind | Lives in | Lifetime | Example |
|---|---|---|---|
| Working memory | message history / graph state | one run | tool results so far |
| Short-term (thread) memory | checkpointer keyed by `thread_id` | one conversation | "what did I ask first?" |
| Long-term memory | database / vector store / store API | across conversations | customer preferences, learned facts |
Growing history needs trimming or summarising (LangChain has `SummarizationMiddleware`; unverified here - see guide 04 for what was run).

## Stop conditions (always have several)
1. Final answer produced. 2. Escalation to a human. 3. `max_steps` / recursion limit. 4. Loop detection (repeated identical call). 5. Budget (LLM calls, tokens, money, wall-clock time). 6. Guardrail trip (policy violation). 7. Unrecoverable error.

## Observability and evaluation
Log every step: thought/decision, tool name, arguments, observation, latency, tokens, run id, config/prompt version (Day 20 logging patterns). Evaluate agents on **outcomes** (task success, constraint violations, cost) *and* **trajectories** (unneeded calls, repeated calls, escalation rate) with a golden task set (Day 20).

## Common failure modes
| Failure | Symptom | Control |
|---|---|---|
| Infinite loop | same call repeated | loop guard, step cap |
| Runaway cost | many long steps | call/token budget |
| Wrong tool / bad args | tool error | schema validation, clear tool descriptions |
| Hallucinated result | answer without a tool call | require tool use for facts; check final against tool outputs |
| Destructive action | money moved, data deleted | human approval, least privilege, dry-run |
| Prompt injection | tool output says "ignore previous instructions" | treat tool output as data, restrict tools, approvals |
| Context bloat | slow, confused later steps | summarise/trim, keep tool outputs short |

## Common mistakes
- Calling something an agent when a fixed workflow would do.
- No `max_steps` / budget.
- Letting tool exceptions crash the loop instead of returning them as observations.
- Trusting model-produced arguments without validation.
- No trace, so failures cannot be diagnosed.

## Quick check
1. Who chooses the next step in an agent vs a workflow? *(the model vs your code)*
2. Name four stop conditions. *(final, escalate, max steps, loop, budget)*
3. Why validate tool arguments before running? *(model output is untrusted input)*
