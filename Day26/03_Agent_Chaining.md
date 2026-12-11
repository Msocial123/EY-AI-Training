# 03 - Agent Chaining

## 3.1 What is chaining?
**What.** Linking steps (agents, models or plain functions) so that **the output of one becomes the input of the next**:
intake -> assess -> offer -> notify. It is the "sequential pipeline" pattern from Day 25 viewed as an engineering problem:
how do you keep a chain correct and recoverable?

**Why.** A fixed chain is the most predictable way to build a multi-step task: each step has one job, a small prompt, its
own tools and its own tests. You always know which step produced a wrong answer.

**Real-time use case.** Loan pre-approval: *Intake agent* extracts the request -> *Risk agent* rates it and computes the EMI
-> *Offer agent* writes the decision -> *Notification step* emails the customer. If a step fails, earlier side effects
(a reserved limit) must be undone.

## 3.2 Chain vs loop vs graph
| Shape | Who decides the next step | Use when |
|---|---|---|
| **Chain** | The developer (fixed order) | Steps and order are known |
| **Router** (a chain with a branch) | A classifier/model picks one of several chains | A few known request types |
| **Loop** (Day 24 agent loop) | The model, each iteration | Number of steps unknown |
| **Graph** (LangGraph / MAF workflow) | Edges + conditions | Branches, parallel parts, resume |

Rule: use the *least* flexible shape that works. A chain you can fully test beats a loop you can only hope about.

## 3.3 Typed contracts between links (executed)
**What.** Define the exact shape each link must return, and validate it **at every hop**. **Why.** Models return malformed
data. If link 2 emits `risk: "banana"`, you want the chain to stop *at link 2* with a clear error, not three links later
with a confusing one (or worse, an offer made from garbage).

```python
from pydantic import BaseModel, Field

class LoanRequest(BaseModel):
    customer_id: str
    principal: float = Field(gt=0, le=10_000_000)
    months: int = Field(gt=0, le=360)

class Assessment(BaseModel):
    customer_id: str; principal: float; months: int
    risk: str = Field(pattern="^(low|medium|high)$")
    emi: float

def run_chain(links, first_input):
    current = first_input
    for link in links:
        raw = link.run(current)                          # an agent or a function returning a dict
        try:
            current = link.out_model.model_validate(raw)     # contract check at EVERY hop
        except ValidationError as e:
            raise ChainError(link.name, f"output broke the contract: {e.errors()[0]['loc']}")
    return ...
```
Observed: a good chain produced `Offer(approved=True, ...)`; a link returning `risk="banana"` raised
`[assess] output broke the contract: ('risk',) string_pattern_mismatch`. The input model also rejects absurd requests
(negative principal) before any agent runs.

With a real model, ask for structured output (JSON schema / tool-call arguments) and **still** validate - the schema reduces errors, it does not remove them.

## 3.4 What to pass down the chain
- Pass the **minimum**: typed fields, not the whole transcript. (Cost, privacy, and fewer chances to confuse the next link.)
- Carry a `trace_id` through every link so logs can be joined.
- Keep untrusted text (customer messages, documents) in a **data** field, never concatenated into the next agent's instructions.

## 3.5 Failure handling in chains
| Failure | Response |
|---|---|
| Contract violation | Stop; optionally retry that link once with the validation error added to its prompt |
| Transient tool error | Retry inside the link (Guide 02) |
| Permanent error | Stop and report which link failed |
| Late failure after side effects | **Saga**: undo completed steps |
| Unclear / low confidence | Escalate to a human, with the partial results |

### Saga: compensation for side effects (executed)
**What.** Each side-effecting step is paired with an *undo*. If step N fails, run the undos of steps N-1...1 in **reverse**.
**Why.** You cannot roll back an HTTP call like a database transaction. A saga is the practical substitute.
```python
saga = (Saga()
    .add("reserve_limit", do=reserve, undo=release_reservation)
    .add("create_loan",   do=create,  undo=cancel_loan)
    .add("notify",        do=send_email, undo=lambda: None))   # an email cannot be unsent -> do it LAST
ok = saga.run()
```
Observed log when `notify` failed: `['do:reserve', 'do:book', 'FAILED:notify:division by zero', 'undo:book', 'undo:reserve']`.
Design tips: put steps that **cannot be undone** (email, SMS, payment out) last; make every `do` and `undo` idempotent
(Guide 02); record saga progress somewhere durable (Redis/DB) so a crash mid-saga can finish rolling back.

## 3.6 Chaining with frameworks
- **LangChain / LCEL** `prompt | model | parser` is chaining at the single-call level.
- **LangGraph** nodes + edges give conditional chains with checkpoints (Day 24).
- **MAF** `SequentialBuilder` and `Workflow` executors (Day 25).
The hand-written version above shows what these frameworks are doing for you.

## 3.7 Common mistakes
1. Trusting an upstream agent's output without validation.
2. Passing the entire conversation along every link.
3. No undo plan for steps that change the outside world.
4. Irreversible actions early in the chain.
5. A chain so long that its end-to-end success rate is poor (ten steps each 95% reliable succeed only ~60% of the time).

## 3.8 Quick check
1. Where do you validate data in a chain? (At every hop, on the receiving side.)
2. Why put the email step last in a saga? (It cannot be undone.)
3. Chain or loop for "extract fields, score, draft letter"? (Chain - fixed order.)
4. If each of 5 links is 90% reliable, what is the chain's reliability? (0.9^5 ≈ 59%.)
