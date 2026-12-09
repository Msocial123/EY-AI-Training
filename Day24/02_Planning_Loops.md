# 02 - Planning Loops

## What
A **planning loop** is the control pattern that decides how an agent breaks a task into steps and revises them. The three classic patterns:

| Pattern | Core idea | LLM calls |
|---|---|---|
| **ReAct** (Reason + Act) | Each iteration: think, call one tool, observe, think again | one per decision |
| **Plan-and-Execute** | One call writes the whole plan; code runs the steps; replan only on failure; one call writes the answer | few and predictable |
| **Reflexion / critic loop** | Draft, **critique** against a check, revise; repeat until the check passes or rounds run out | one per round |
Other patterns you will meet: tree/graph search over alternative plans (Tree of Thoughts style), planner + specialist sub-agents (supervisor), and "todo-list" planning where the agent maintains an explicit task list (LangChain `TodoListMiddleware`, demonstrated in guide 04).

## Why
The pattern sets cost, latency, adaptability and failure behaviour. ReAct adapts to surprises but pays for every step; Plan-and-Execute is cheaper when the path is predictable but brittle; a critic loop buys quality when you can *verify* the answer.

## Real-time use case
"EMI for 5,00,000 at 12% for 24 months, and is there a penalty to foreclose a floating-rate loan?" Two independent facts: a calculation and a policy lookup. The path is known up front, so Plan-and-Execute fits; if the policy tool returned something unexpected, ReAct's step-by-step adaptation would help.

## Executed comparison (`code/planning_patterns.py`, `02_planning_loops_compared.py`)
Planners are **scripted** (no real reasoning); tools and the critic are **real code**. Ground-truth EMI computed by the tool: **23,536.74** (formula `P*r*(1+r)^n / ((1+r)^n - 1)`, `r = 12/12/100`).

| Pattern | LLM calls | Tool calls | Critic |
|---|---|---|---|
| ReAct | 3 | 2 | PASS |
| Plan-and-Execute | 2 | 2 | PASS |
| Plan-and-Execute, first plan has a bad argument, then replans | 3 | 3 | PASS |
| Reflexion (drafts fail twice, third passes) | 3 | 0 | PASS |
| Plan-and-Execute with a planner that never recovers (replan budget 1) | stops | - | `FAILED` (no infinite loop) |

Read this carefully: the counts are **structural** consequences of each pattern with this script. They are not measurements of speed or accuracy with a real model, where a plan may be wrong more often or ReAct may take more steps.

### Pattern sketches
**ReAct** - already implemented as `run_agent` in guide 01. Prompt shape:
```text
Thought: I need the EMI first.            -> action: calculate_emi(...)
Observation: 23536.74
Thought: now the foreclosure rule.       -> action: lookup_policy("foreclosure")
Observation: Floating rate loans have no prepayment penalty...
Final answer: ...
```
**Plan-and-Execute**
```python
plan = planner_llm(task)                       # 1 LLM call -> [{"tool": ..., "args": ...}, ...]
while True:
    for step in plan:                          # tools run in code, NO LLM per step
        try: results.append(TOOLS.call(step["tool"], step["args"]))
        except Exception as e: failed = e; break
    if not failed: break
    if replans >= MAX_REPLANS: return "FAILED"            # always bound the replanning
    plan = planner_llm(task, error=failed)     # replan WITH the failure in context
answer = synthesize_llm(task, results)         # 1 LLM call
```
**Reflexion with a verifiable critic**
```python
def critic(answer):        # CODE, not an LLM: exact EMI present? floating-rate fact stated?
    problems = []
    if f"{emi:,.2f}" not in answer: problems.append("missing exact EMI")
    if "no prepayment penalty" not in answer.lower(): problems.append("missing floating-rate statement")
    return problems
for draft in writer_llm.revise_until_ok(...):  # at most max_rounds
    if not critic(draft): return draft
```
Critic quality is the whole game: a vague LLM critic can approve wrong answers or never approve anything. Prefer **verifiable** checks (schema, numbers, policy rules) and cap the rounds.

## Choosing a pattern
| Situation | Prefer |
|---|---|
| Unknown path; each result changes what to do | ReAct |
| Known multi-step path; steps are mechanical | Plan-and-Execute (+ replan) |
| Output has a checkable quality bar | add a Reflexion/critic round |
| Long task with many parts | explicit todo list / plan state, ReAct inside each step |
| Risky actions | any pattern + approval gates |
| Very simple task | no agent: a workflow or a single call |
Combining is normal: plan, execute each step with ReAct, run a critic at the end. LangGraph (guide 05) lets you draw exactly that.

## Replanning rules
1. Replan only on *failure signals* (tool error, failed check), not every step.
2. Put the failure in the planner's context so it can change course.
3. Bound replans (the demo uses 2) and then **escalate**, never loop.
4. Keep the completed steps' results; do not redo side-effecting steps.

## Common mistakes
- Planning once and never checking results (brittle).
- Replanning forever.
- Critic that is itself an unverified LLM opinion.
- Using ReAct for 12 mechanical steps (pays 12 model calls).
- Re-running a side-effecting step after replanning (double transfer).

## Quick check
1. Which pattern uses the fewest LLM calls on a predictable task? *(Plan-and-Execute)*
2. Why is a code-based critic preferable? *(deterministic, free, verifiable)*
3. What must always bound a replan loop? *(a max replans count, then escalate)*
