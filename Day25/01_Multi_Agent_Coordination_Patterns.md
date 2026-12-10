# 01 - Multi-Agent Coordination Patterns

## 1.1 What is a multi-agent system?
**What.** Several agents (each = model + instructions + tools, from Day 24) that cooperate on one goal. A
*coordination pattern* is the agreed way they take turns, pass work, share information and decide when to stop.

**Why.** One agent with 40 tools and a 5-page prompt gets confused, slow and expensive. Splitting into specialists gives
(a) smaller prompts and tool lists per agent, (b) parallel work, (c) independent checking (a second agent reviews the
first), (d) separate permissions (only the payments agent may move money).

**Real-time use case.** A bank's "loan desk" assistant: a *policy agent* (reads rules), a *calculation agent* (EMI,
eligibility), a *risk agent* (flags concerns) and a *writer agent* (customer letter), coordinated by a supervisor.

### Honest warning: multi-agent is not free
Every extra agent adds model calls (cost, latency) and new failure modes (lost context, loops, conflicting answers).
**Rule: start with one agent plus tools. Split only when you can name the concrete problem a split solves.**
Microsoft's own docs give the same advice: use the simplest pattern that fits.

## 1.2 The seven patterns (all implemented in `code/multi_agent_patterns.py`)
| # | Pattern | Who decides the next step | Best for | Main risk |
|---|---|---|---|---|
| 1 | Supervisor / orchestrator-worker | One supervisor | Mixed requests needing several specialists | Supervisor is a bottleneck and single point of failure |
| 2 | Handoff / routing | The current agent hands control over | Customer support, triage | Ping-pong loops between agents |
| 3 | Sequential pipeline | Fixed order | Draft -> review -> publish | Errors flow downstream |
| 4 | Concurrent fan-out / fan-in | Developer (all at once) | Independent checks, multiple perspectives | Aggregation of conflicting answers; cost x N |
| 5 | Group chat / maker-checker | A selector or manager | Debate, review loops | Endless discussion without a round limit |
| 6 | Shared state / blackboard | Nobody - agents read/write shared data | Many agents contributing parts | Conflicting writes |
| 7 | Agent as a tool | The parent agent | Reusing a specialist inside another agent | Parent must handle the child's errors |

### Pattern 1 - Supervisor / orchestrator-worker
**What.** One supervisor reads the request, picks workers, collects results. Workers never talk to each other.
**Why.** Central control, easy to log and audit. **Use case.** "Give me the EMI and the foreclosure policy" -> supervisor
calls the loan worker and the policy worker, then merges.
```python
def supervisor(task, workers, max_steps=5):
    plan = []
    t = task.lower()
    if "emi" in t or "loan" in t: plan.append("loan")
    if "policy" in t or "rtgs" in t: plan.append("policy")
    results = {}
    for step, name in enumerate(plan[:max_steps]):   # budget guard
        results[name] = workers[name].run(task)
    return results
```
In production the `if` lines are replaced by an LLM that returns a worker name from a closed list. Always validate that
returned name against the list - never `getattr(workers, llm_output)`.

### Pattern 2 - Handoff
**What.** Control (and the conversation) moves from one agent to another; the receiver now owns the user.
**Why.** The specialist answers directly with full context, with no extra middleman hop. **Use case.** Support triage
hands a billing question to the billing agent, which keeps talking to the customer.
```python
def handoff(task, agents, start, max_hops=4):
    current, path = start, []
    for _ in range(max_hops):
        reply, nxt = agents[current](task)      # each agent returns (reply, next_agent_or_None)
        path.append(current)
        if nxt is None:
            return reply, path
        current = nxt
    raise RuntimeError(f"handoff exceeded {max_hops} hops: {path}")   # ping-pong guard
```
**Supervisor vs handoff:** in a supervisor design the user always talks to the supervisor; in handoff the user ends up
talking to the specialist.

### Pattern 3 - Sequential pipeline
**What.** Stage N output = stage N+1 input. **Why.** Predictable and easy to debug. **Use case.** researcher -> writer ->
compliance reviewer for a customer notice.
```python
def pipeline(task, stages):
    current = task
    for st in stages:
        current = st.run(current)
    return current
```

### Pattern 4 - Concurrent fan-out / fan-in
**What.** Run independent agents at the same time, then combine. **Why.** Latency = slowest agent, not the sum.
**Use case.** Legal, risk and cost agents all review a loan request in parallel.
```python
async def fan_out_fan_in(task, agents, aggregate, timeout=2.0):
    async def one(a):
        try:
            return a.name, await asyncio.wait_for(asyncio.to_thread(a.run, task), timeout)
        except Exception as e:                      # one failing branch must not kill the others
            return a.name, f"ERROR({type(e).__name__})"
    pairs = await asyncio.gather(*(one(a) for a in agents))
    return aggregate(dict(pairs))
```
Decide in advance what the aggregator does when branches disagree (majority vote? most cautious wins? ask a human?).

### Pattern 5 - Group chat and maker-checker
**What.** Agents take turns in one shared conversation; a selector (function or manager agent) picks the next speaker.
Maker-checker is the two-agent special case: one drafts, one critiques, repeat until approved.
**Why.** Independent critique catches errors a single agent misses. **Use case.** Maker drafts an RTGS explanation, checker
insists it states "no maximum limit".
```python
def maker_checker(task, maker, checker, max_rounds=3):
    feedback = None
    for r in range(1, max_rounds + 1):
        draft = maker(task, feedback)
        feedback = checker(draft)        # None = approved
        if feedback is None:
            return draft
    return None                          # not approved in budget -> escalate to a human
```
**Always set `max_rounds`.** Without it two polite agents can agree to keep improving forever.

### Pattern 6 - Shared state (blackboard)
**What.** Agents don't message each other; they read and write one shared data store. **Why.** Loose coupling - add an
agent without changing others. **Use case.** Mortgage workflow: income agent writes `verified_income`, property agent
writes `valuation`, decision agent reads both.
```python
class Blackboard:
    def write(self, agent, key, value):
        if key in self.data and self.data[key] != value:
            self.log.append((agent, key, "OVERWRITE"))     # surface conflicts, never hide them
        ...
```

### Pattern 7 - Agent as a tool
**What.** Wrap a whole agent as a function the parent can call. **Why.** The parent keeps control of the conversation;
the child is invisible to the user. **Use case.** A general assistant calls a `tax_expert` agent only when needed.
```python
def as_tool(agent):
    def tool(request: str) -> str:
        return agent.run(request)
    tool.__name__ = f"ask_{agent.name}"
    return tool
```
Microsoft's guidance summarises the trade-off well: with *agents as tools* **the model decides** what runs; with
*workflows* **the developer decides**. Production systems commonly combine both.

## 1.3 How to choose
```
Is one agent + tools enough?                -> yes: STOP, use one agent
Is the order fixed and known?               -> sequential pipeline (or workflow graph)
Are the sub-tasks independent?              -> concurrent fan-out/fan-in
Does a specialist need to take over?        -> handoff
Do you need a human-readable debate/review? -> group chat / maker-checker
Is the plan unknown until runtime?          -> supervisor or planner-style (magentic)
```

## 1.4 Common mistakes
1. Building 6 agents for a task one agent handles. (Cost x6, quality unchanged.)
2. No stop condition: no `max_rounds`, `max_hops` or token budget.
3. Passing the full conversation to every agent (cost explosion; leaks sensitive data to agents that do not need it).
4. Trusting one agent's output as another's instructions (prompt-injection path - see Guide 06).
5. Letting two agents write the same state with no conflict handling.

## 1.5 Quick check
1. Name two patterns where the developer fixes the order, and two where a model decides.
2. Why does handoff need a hop limit?
3. When is a pipeline better than group chat?

**Answers.** 1) Pipeline, concurrent (developer); supervisor, handoff, agent-as-tool (model). 2) Agent A can hand to B and
B back to A indefinitely. 3) When steps are known and fixed - cheaper, more predictable, easier to test.
