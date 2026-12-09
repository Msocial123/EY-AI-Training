# 07 - Labs, Quiz and Cheat Sheet

## Labs (about 4 hours)
| Lab | Task | Done when |
|---|---|---|
| 1 | Run `01_agent_loop_from_scratch.py`. Add a scenario where the model calls `check_balance` for an unknown account | Observation shows the error and the loop recovers or escalates |
| 2 | In `agent_core.py` add a wall-clock budget (`max_seconds`) and a test | New status `timeout` and a passing test |
| 3 | Run `02_planning_loops_compared.py`. Change the task to need 3 tool calls; predict LLM/tool counts for each pattern before running | Predictions match the table |
| 4 | Write a stricter critic (e.g. must cite the policy sentence) and watch Reflexion rounds change | Rounds increase; no infinite loop |
| 5 | In `03_langchain_agents.py` add a second protected tool and change `interrupt_on` to `{"transfer_funds": True, "check_balance": False}` | Only the transfer pauses |
| 6 | Add `ModelCallLimitMiddleware(run_limit=3, exit_behavior="end")` to the scripted agent in 3a and read the final message | You can explain which limit fired |
| 7 | In `06_langgraph_plan_execute_replan.py` add a `validate` node that rejects transfers above 1,00,000 *before* the approval step | Over-limit never reaches the human prompt |
| 8 | Replace `policy_brain` in `05_...` with a real model: `init_chat_model(os.environ["MODEL"]).bind_tools(tools)` | Same graph answers via a real model (needs API key) |
| 9 | Run the live example (`07_live_model_example.py`) and attach 10 tasks from the Day 20 golden-set style | Pass rate over 5 repeats per task |
| 10 | Draw the plan graph with `draw_mermaid()` and compare to your whiteboard design | Diagram matches the code |

## Quiz
1. What distinguishes an agent from a workflow? **The model chooses the next step at run time.**
2. List the stages of the agent loop. **Decide/plan, act, observe, check stop (then repeat).**
3. Why feed tool errors back as observations? **So the model can self-correct instead of the run crashing.**
4. Which pattern gives fewest LLM calls on a known multi-step path? **Plan-and-Execute.**
5. What makes a critic loop trustworthy? **A verifiable check (code), capped rounds.**
6. What does `create_agent` return? **A compiled LangGraph; call `invoke({"messages": [...]})`.**
7. What are required for human approval in LangChain/LangGraph? **A checkpointer, `interrupt`/`HumanInTheLoopMiddleware`, same `thread_id` on resume.**
8. Where must `interrupt()` be placed relative to side effects, and why? **Before them: the node re-runs from its start on resume.**
9. What is the default LangGraph recursion limit in 1.3.0, and what should you do? **About 10,000 (10007 observed); set it explicitly and add budgets.**
10. Where did `AgentExecutor` go in LangChain 1.x? **To the separate `langchain-classic` package.**
11. What is a reducer? **A function that merges state updates, e.g. `operator.add` appends lists.**
12. Why can't scripted-model tests prove an agent is good? **They test plumbing, not model decisions.**

## Cheat sheet
| Task | Snippet |
|---|---|
| Tool | `@tool` on a typed function with a clear docstring |
| Agent | `create_agent(model, tools, system_prompt=..., middleware=[...], checkpointer=...)` |
| Invoke | `agent.invoke({"messages": [HumanMessage("...")]}, {"configurable": {"thread_id": "t1"}})` |
| Real model | `init_chat_model("<provider>:<model>")` |
| Call cap | `ToolCallLimitMiddleware(run_limit=6, exit_behavior="end")` |
| Approval | `HumanInTheLoopMiddleware(interrupt_on={"tool": True})`; resume `Command(resume={"decisions": [{"type": "approve"}]})` |
| Plan list | `TodoListMiddleware()` -> `result["todos"]` |
| Typed answer | `response_format=MyPydanticModel` -> `result["structured_response"]` |
| Graph | `g = StateGraph(State); g.add_node(...); g.add_edge(START, "n"); g.add_conditional_edges("n", fn); app = g.compile(checkpointer=InMemorySaver())` |
| Append reducer | `Annotated[list[str], operator.add]` |
| Route + update | `return Command(update={...}, goto="next")` |
| Parallel fan-out | `[Send("node", {"item": i}) for i in items]` |
| Retry | `add_node(..., retry_policy=RetryPolicy(max_attempts=3, retry_on=ConnectionError))` |
| Pause / resume | `interrupt({...})` ... `app.invoke(Command(resume=value), cfg)` |
| Limit loops | `app.invoke(inp, {"recursion_limit": 15})` |
| Prebuilt tool node | `ToolNode(tools, handle_tool_errors=True)` + `tools_condition` |
| History | `list(app.get_state_history(cfg))`, `app.get_state(cfg).next` |
| Diagram | `app.get_graph().draw_mermaid()` |

## Agent readiness checklist
- [ ] A simpler workflow was considered and rejected for a stated reason
- [ ] Tools: clear descriptions, typed arguments, small outputs, read/write separated
- [ ] Arguments validated in code; business limits enforced in code
- [ ] Side-effecting tools require human approval; `interrupt()` before side effects
- [ ] Stop conditions: final, escalate, step cap, loop guard, budgets, **explicit recursion limit**
- [ ] Tool errors returned as observations; transient errors retried; replans bounded
- [ ] Durable checkpointer, thread ids, retention and redaction decided
- [ ] Traces and logs with run id, prompt/model/tool versions; PII redacted
- [ ] Evaluated with a golden task set on a real model (pass rates, intervals, trajectory metrics)
- [ ] Framework versions pinned; upgrade runs the tests
