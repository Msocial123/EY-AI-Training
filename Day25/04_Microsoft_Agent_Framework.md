# 04 - Microsoft Agent Framework (MAF)

## 4.1 What is MAF?
**What.** Microsoft's open-source framework for building agents and multi-agent workflows in **Python and .NET**. It is
the successor to both **Semantic Kernel** and **AutoGen** and reached **1.0** (stable) for both languages. It has two
pillars:
1. **Agents** - model + instructions + tools (+ sessions/memory).
2. **Workflows** - a graph of steps (agents or plain code) with typed messages, routing, **checkpointing** and
   **human-in-the-loop**. Execution proceeds in *supersteps* (Pregel-style): all ready steps run, messages are
   delivered, then the next superstep begins.

It also speaks **MCP** (use MCP servers as tools) and **A2A** (talk to remote agents), and has providers for Foundry,
Azure OpenAI, OpenAI, Anthropic and others.

**Why.** One consistent model across languages, production features built in (state, resume, approvals, observability),
and ready-made multi-agent orchestrations so you do not hand-write the coordination logic from Guide 01.

**Real-time use case.** A loan-processing service: `intake -> (policy agent || risk agent) -> underwriter agent ->
human approval -> notification`. The workflow checkpoints after each superstep so a crash resumes where it stopped.

## 4.2 Install (checked 10 Dec 2026)
```bash
pip install agent-framework==1.27.0 agent-framework-orchestrations==1.4.2 agent-framework-foundry==2.0.0
```
`agent-framework` pulls in the core packages; orchestrations and Foundry are separate distributions.

## 4.3 An Agent with tools (executed offline with a scripted model)
```python
from agent_framework import Agent, tool
from agent_framework_foundry import FoundryChatClient        # or any other chat client
from azure.identity import DefaultAzureCredential

@tool(approval_mode="never_require")                          # "always_require" = human must approve each call
def emi(principal: float, annual_rate_pct: float, months: int) -> float:
    """Reducing-balance EMI for a loan."""                     # docstring = description the model sees
    return bt.calculate_emi(principal, annual_rate_pct, months)

client = FoundryChatClient(project_endpoint=..., model="<deployment>", credential=DefaultAzureCredential())
agent = Agent(client, "You are a loan assistant.", name="loan", tools=[emi])
result = await agent.run("EMI for 5 lakh at 12% for 24 months?")
print(result.text)
```
Constructor shape (verified): `Agent(client, instructions=None, *, name=, description=, tools=, middleware=,
context_providers=, ...)`. The **client is the first argument**.

### How we ran it without an API key
`code/maf_scripted.py` defines `ScriptedClient(FunctionInvocationLayer, BaseChatClient)`. MAF's *real* tool-calling loop
runs; only the model's decision is scripted. Message flow seen in the test:
`assistant(function_call) -> tool(function_result) -> assistant(text)`. This proves the plumbing, **not** model quality.

## 4.4 Using MCP tools in MAF (executed)
```python
import sys
from agent_framework import MCPStdioTool, MCPStreamableHTTPTool

mcp = MCPStdioTool(name="bank", command=sys.executable, args=["mcp_bank_server.py"])
async with mcp:                                   # starts the server process and lists its tools
    agent = Agent(client, "You are a loan assistant.", tools=[mcp])
    print((await agent.run("EMI for 5 lakh at 12%, 24 months?")).text)

remote = MCPStreamableHTTPTool(name="bank", url="https://mcp.example.com/mcp")   # remote server
```
Observed: `mcp.functions` listed `['calculate_emi', 'lookup_policy', 'check_balance', 'loan_review']` - the **prompt**
`loan_review` is exposed as a callable too (`load_prompts=True` by default). Pass `load_prompts=False` if you do not want
that. Tool results come back as a JSON string such as `{"result": 23536.74}`.

## 4.5 The five built-in orchestrations
```python
from agent_framework.orchestrations import (SequentialBuilder, ConcurrentBuilder, GroupChatBuilder,
                                            HandoffBuilder, MagenticBuilder)
```
| Orchestration | Pattern (Guide 01) | Who decides | Executed here? |
|---|---|---|---|
| `SequentialBuilder` | Pipeline | Order of the list | Yes |
| `ConcurrentBuilder` | Fan-out / fan-in | All run, then aggregator | Yes |
| `GroupChatBuilder` | Group chat | Selection function or manager agent | Yes |
| `HandoffBuilder` | Handoff | The agents (via injected `handoff_to_<name>` tools) | Yes |
| `MagenticBuilder` | Planner-led (Magentic-One) | A manager that plans and tracks progress | **No** (needs a real LLM) |

All builders: `Builder(participants=[...], ...).build()` returns a workflow; `await wf.run("...")` returns a result;
`result.get_outputs()` gives the outputs. Streaming: `async for event in wf.run("...", stream=True)`.

### Sequential (executed)
```python
wf = SequentialBuilder(participants=[researcher, writer, reviewer]).build()
out = (await wf.run("RTGS limits")).get_outputs()[0]
print(out.text)       # APPROVED: DRAFT using [FACTS about: RTGS limits]
```
Each participant sees the conversation so far; the output is the last participant's `AgentResponse`.

### Concurrent + custom aggregator (executed)
```python
wf = ConcurrentBuilder(participants=[legal, risk, cost]).build()
# default output: replies simply concatenated, no separator -> "legal: compliantrisk: lowcost: 2 lakh"

async def verdict(results):                       # results: list[AgentExecutorResponse]
    return " | ".join(f"{r.executor_id}={r.agent_response.messages[-1].text}" for r in results)
wf = ConcurrentBuilder(participants=[legal, risk, cost]).with_aggregator(verdict).build()
```
Always write an aggregator for real use - the default is only a concatenation.

### Group chat (executed)
```python
def round_robin(state):                           # state.current_round, state.participants
    names = list(state.participants)
    return names[state.current_round % len(names)]

wf = GroupChatBuilder(participants=[analyst, critic], selection_func=round_robin,
                      max_rounds=4, output_from="all").build()
```
Observed: analyst, critic, analyst, critic, then the orchestrator ends with *"The group chat has reached the maximum
number of rounds."* Instead of `selection_func` you can pass `orchestrator_agent=` (a manager agent picks speakers) or
`termination_condition=` to stop early. **Without `output_from="all"` you only get the final message.**

### Handoff (executed)
```python
wf = (HandoffBuilder(participants=[triage, billing])
      .with_start_agent(triage)
      .add_handoff(triage, [billing])             # who may hand to whom
      .build())
```
Observed facts you will hit in practice:
- Every participant must be created with `require_per_service_call_history_persistence=True`, otherwise `build()` raises
  `ValueError` (our `make_agent` helper sets it).
- MAF injects tools named `handoff_to_<agent>`; the model calls one to transfer control.
- After the receiving agent answers, the run state is `IDLE_WITH_PENDING_REQUESTS` - the workflow is waiting for the
  user's next message (a handoff conversation is interactive, not one-shot).
- `.with_autonomous_mode`, `.enable_return_to_previous`, `.with_termination_condition` tune this behaviour.
- A warning appears if a participant has no outgoing handoff - harmless for a leaf agent.

### Magentic (explained, not executed)
`MagenticBuilder(participants=[...], manager_agent=..., enable_plan_review=True, max_round_count=..., max_stall_count=...)`
builds a plan, assigns steps, tracks a progress ledger and re-plans when stuck (Magentic-One). Use for open-ended tasks
where the steps are unknown in advance; set `max_stall_count` and `max_round_count` and consider plan review by a human.

## 4.6 Workflows: a graph you design (executed)
Use a custom workflow when *you* want to decide the route, mix code with agents, fan out/in, checkpoint, or pause for a
human.
```python
from typing_extensions import Never
from agent_framework import Executor, WorkflowBuilder, WorkflowContext, handler, FileCheckpointStorage

class LoanStep(Executor):
    def __init__(self): super().__init__(id="loan")
    @handler
    async def run(self, request: str, ctx: WorkflowContext[str]) -> None:
        await ctx.send_message(f"EMI={bt.calculate_emi(500000, 12, 24)}")     # to downstream steps

class Collect(Executor):
    def __init__(self): super().__init__(id="collect")
    @handler
    async def run(self, parts: list[str], ctx: WorkflowContext[Never, str]) -> None:   # fan-in gets a LIST
        await ctx.yield_output(" | ".join(sorted(parts)))                      # final workflow output

wf = (WorkflowBuilder(start_executor=classify, checkpoint_storage=FileCheckpointStorage("ckpt"))
      .add_fan_out_edges(classify, [loan, policy])
      .add_fan_in_edges([loan, policy], collect)
      .build())
result = await wf.run("rtgs loan")
print(result.get_outputs())     # ['EMI=23536.74 | POLICY=RTGS minimum amount is 2,00,00']
```
Key syntax: `WorkflowContext[T_out, T_yield]` - first type is what `send_message` may send, second is what `yield_output` may
yield (`Never` = sends nothing). Other edge builders: `add_edge`, `add_chain`, `add_switch_case_edge_group`,
`add_multi_selection_edge_group`. **Note:** `start_executor` is passed to the `WorkflowBuilder(...)` constructor in 1.x.

### Checkpoint and resume (executed)
Four checkpoint files were written for the run above (one per superstep). To resume:
```python
storage = FileCheckpointStorage("ckpt")
cps = await storage.list_checkpoints(workflow_name=wf.name)
chosen = next(c for c in cps if c.iteration_count == 1)
result = await wf.run(checkpoint_id=chosen.checkpoint_id, checkpoint_storage=storage)
```
Observed: resuming from iteration 1 replays the remaining work and yields the output again; resuming from the *last*
checkpoint has nothing left to do (empty outputs). Executors must be **deterministic or idempotent** because steps after
the checkpoint run again.

## 4.7 Agents as tools vs workflows (the decision)
- **Agent as a tool:** parent LLM decides when to call a specialist. Flexible, less predictable.
- **Workflow:** your code decides the order. Predictable, auditable, testable.
- Combine: a workflow step may itself be an agent that uses other agents as tools.

## 4.8 Common mistakes
1. Copying preview-era code (old import paths such as `_workflows` submodules; older builder method names).
2. Forgetting `output_from="all"` in group chat and wondering where the debate went.
3. Handoff agents missing `require_per_service_call_history_persistence=True`.
4. Using the default concurrent aggregator in production.
5. Non-idempotent executors with checkpoints (resume repeats a payment).
6. Treating a scripted-test pass as proof the agent behaves well with a real model.

## 4.9 Quick check
1. Two pillars of MAF? (Agents, Workflows.)
2. Which orchestration needs a manager that plans? (Magentic.)
3. What does `Never` mean in `WorkflowContext[Never, str]`? (The executor sends no downstream messages; it only yields output.)
4. Why must executors be idempotent when checkpointing? (Steps replay after resume.)
