# Day 24 - Agents: Lifecycle, Planning Loops, LangChain and LangGraph

EY AI Training | Beulix Solutions

## Topics covered

| # | Guide | Agenda item |
|---|-------|-------------|
| 01 | `01_Agent_Lifecycle.md` | Agent lifecycle |
| 02 | `02_Planning_Loops.md` | Planning loops (ReAct, Plan-and-Execute, Reflexion) |
| 03 | `03_Tools_and_Safe_Agent_Design.md` | Supporting: tools, validation, approvals, guardrails |
| 04 | `04_LangChain.md` | Framework: LangChain (1.x) |
| 05 | `05_LangGraph.md` | Framework: LangGraph |
| 06 | `06_Choosing_Testing_and_Productionising.md` | Choosing a framework, testing, going to production |
| 07 | `07_Labs_Quiz_Cheatsheet.md` | Labs, quiz, cheat sheet, checklist |

Every guide follows: **What -> Why -> Real-time use case -> Syntax and examples -> Common mistakes -> Quick check.**

## The running example
A fictional **bank operations agent** with tools to look up policy, compute EMI, check balance and transfer funds. The same task and tools are implemented four ways: from scratch, as three planning patterns, with LangChain `create_agent`, and as LangGraph graphs (ReAct with memory, and plan-execute-replan with human approval before money moves).

## Run the code (no accounts or API keys needed)

```bash
cd code
pip install langchain==1.5.3 langgraph==1.3.0 pytest
python 01_agent_loop_from_scratch.py      # lifecycle + 6 failure/termination scenarios
python 02_planning_loops_compared.py      # ReAct vs Plan-and-Execute vs Reflexion on one task
python 03_langchain_agents.py             # create_agent, middleware, human approval, todos, structured output
python 04_langgraph_core_concepts.py      # state, reducers, loops, Command, Send, retries, checkpoints, interrupt
python 05_langgraph_react_with_memory.py  # hand-built ReAct graph + thread memory
python 06_langgraph_plan_execute_replan.py  # plan -> execute -> replan -> approve -> answer
pytest -q                                 # 10 tests (all demos run clean + unit tests)
# 07_live_model_example.py                # needs a provider package + API key (not run in the build)
```

## Read this first - honest labelling

| Item | Status |
|------|--------|
| Agent loop, planning patterns, tool validation, loop/budget guards | **Executed** |
| LangChain `create_agent` + middleware, LangGraph graphs, interrupts, checkpointers, retries, Send/Command | **Executed** against langchain 1.5.3, langchain-core 1.9.0, langgraph 1.3.0 |
| The "language model" in every demo | **Scripted or rule-based stand-ins - they do not reason.** They make loop behaviour reproducible. Planning-pattern call counts are *structural* facts about each pattern, not speed or quality benchmarks of real models. |
| `07_live_model_example.py` | **Compile- and import-checked only; never invoked.** `init_chat_model`/`create_agent` signatures confirmed. |
| Persistence | Demos use in-memory checkpointers. Database-backed checkpointers, LangSmith tracing and LangGraph server/deployment are described in guide 06 as patterns and were **not run**. |
| Names of real model IDs | Provider model names change; confirm in your provider's docs |

### Version warning (important for trainers)
LangChain and LangGraph changed a lot recently. Verified in this build:
- `create_agent` lives in `langchain.agents` (LangChain 1.x). `langgraph.prebuilt.create_react_agent` still imports but **emits a deprecation message saying it moved to `langchain.agents`**.
- `AgentExecutor` and `LLMChain` are **no longer in the `langchain` 1.5.3 namespace**; they import from the separate `langchain-classic` package (verified).
- Many blog posts and older courses show the old APIs. Pin versions (`requirements.txt`) and run the demos before the session.

## Push to GitHub

```bash
git clone https://github.com/Msocial123/EY-AI-Training.git
cp -r Day24 EY-AI-Training/ && cd EY-AI-Training
git add Day24 && git commit -m "Add Day 24: Agents, LangChain, LangGraph" && git push
```
