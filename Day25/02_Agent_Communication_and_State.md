# 02 - Agent Communication, Shared State and Guards

## 2.1 What: the three things agents exchange
1. **Messages** - text (and structured content) passed turn by turn.
2. **State** - data that outlives one turn (a case file, an approved amount).
3. **Control** - who acts next (a handoff, a selection, a plan step).

**Why it matters.** Most multi-agent bugs are communication bugs: an agent did not receive a fact, received too much, or
received a stale value.

## 2.2 Message passing vs shared state
| | Message passing | Shared state (blackboard) |
|---|---|---|
| How | Output of A is input to B | All read/write one store |
| Pros | Simple, explicit, easy to log | Loose coupling, parallel friendly |
| Cons | Context grows with every hop | Conflicting writes, hidden dependencies |
| Use when | Linear flows, handoffs | Many contributors to one case file |

**Real-time use case (insurance claim).** Intake agent writes `claim_id`, `policy_no`; fraud agent writes
`fraud_score`; assessor reads both and writes `payable_amount`. Each agent sees only the keys it needs.

**Rule: pass the minimum.** Send an agent only the fields it needs, not the whole transcript. It saves tokens and limits
what a compromised or confused agent can leak or misuse.

## 2.3 Two protocols you will hear about: MCP and A2A
| | MCP (Model Context Protocol) | A2A (Agent2Agent protocol) |
|---|---|---|
| Connects | An agent/app <-> tools, data, prompts | An agent <-> another agent (possibly another vendor/company) |
| Analogy | USB-C port for tools | Phone line between colleagues |
| The other side is | A *server* exposing capabilities | A *peer agent* that reasons and keeps its own state |
| Discovery | `tools/list`, `resources/list` ... | An **Agent Card** (JSON at `/.well-known/agent-card.json`) |
| Typical call | "run `calculate_emi` with these arguments" | "please assess this claim" (a task) |

**Rule of thumb.** Use **MCP** to give an agent hands (tools). Use **A2A** to let an agent ask *another agent* for help
across a boundary (team, vendor, cloud). Both are supported by Microsoft Agent Framework, and Foundry Agent Service lets a
prompt agent call a remote A2A agent through an `A2ATool`.

## 2.4 Guards every multi-agent loop needs
| Guard | Prevents | Example |
|---|---|---|
| Max rounds / hops | Endless debate, ping-pong handoffs | `max_rounds=4`, `max_hops=4` |
| Max model calls / token budget | Runaway cost | Stop and escalate after N calls |
| Timeout per agent | One slow branch blocks all | `asyncio.wait_for(..., 2.0)` |
| Branch failure isolation | One error kills the whole fan-out | catch per branch, return `ERROR(...)` |
| Stall detection | Agents repeating themselves | Magentic's `max_stall_count` |
| Human approval for side effects | Wrong money moved | Approval mode on the transfer tool |

```python
# From-scratch hop guard (tested in test_day25.py::test_handoff_ends_and_detects_pingpong)
for _ in range(max_hops):
    reply, nxt = agents[current](task)
    if nxt is None:
        return reply, path
    current = nxt
raise RuntimeError("handoff exceeded max hops")
```

## 2.5 What happens when an agent fails?
Decide per pattern - do not leave it to chance:
- **Pipeline:** stop and report which stage failed (or retry that stage once).
- **Fan-out:** return partial results with the failed branch marked; let the aggregator decide.
- **Group chat:** skip the speaker or end with "needs human review".
- **Anything touching money/data:** fail closed (do nothing) and escalate.

## 2.6 Common mistakes
1. Appending every agent's full reply to a shared transcript (token cost grows quadratically with agents x turns).
2. Using shared state without recording who wrote what.
3. Assuming A2A and MCP compete. They solve different problems and are often used together.
4. No idempotency: a retried handoff re-runs a side effect (double transfer).

## 2.7 Quick check
1. MCP or A2A: your agent needs to call your company's SQL tool? **MCP.** Ask a supplier's claims agent to assess a claim? **A2A.**
2. Give two reasons to pass only needed fields between agents. (Cost; limits leakage/injection blast radius.)
3. Why log who wrote each blackboard key? (To find and resolve conflicting writes.)
