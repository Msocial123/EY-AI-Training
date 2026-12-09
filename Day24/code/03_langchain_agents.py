"""
Day 24 - Demo 3: LangChain 1.x agents - tools, create_agent, middleware (limits, error handling, human approval,
planning todo list, structured output). Model is SCRIPTED (offline). Verified with langchain 1.5.3 / langgraph 1.3.0.

    pip install langchain langgraph
    python 03_langchain_agents.py
"""
from langchain.agents import create_agent
from langchain.agents.middleware import (HumanInTheLoopMiddleware, TodoListMiddleware, ToolCallLimitMiddleware,
                                         wrap_tool_call)
from langchain.tools import tool
from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import BaseModel

import bank_tools as bt
from scripted_chat import scripted, tool_call
from langchain_core.messages import AIMessage


# ---- 1) Tools: a decorated function. The docstring becomes the description the model sees; type hints become the schema.
@tool
def lookup_policy(topic: str) -> str:
    """Find bank policy text by a topic keyword such as rtgs, imps, foreclosure, dormant or card."""
    return bt.lookup_policy(topic)


@tool
def calculate_emi(principal: float, annual_rate_pct: float, months: int) -> float:
    """Monthly EMI for a loan: principal in rupees, annual interest rate in percent, tenure in months."""
    return bt.calculate_emi(principal, annual_rate_pct, months)


@tool
def transfer_funds(from_account: str, to_account: str, amount: float) -> str:
    """Move money between accounts. Has side effects - requires human approval."""
    return bt.transfer_funds(from_account, to_account, amount)


print("tool name       :", calculate_emi.name)
print("tool description:", calculate_emi.description)
print("tool args schema:", {k: v["type"] for k, v in calculate_emi.args.items()})
assert set(calculate_emi.args) == {"principal", "annual_rate_pct", "months"}
assert calculate_emi.invoke({"principal": 500000, "annual_rate_pct": 12, "months": 24}) == 23536.74   # tools are directly callable


def show(result) -> None:
    for m in result["messages"]:
        extra = f" tool_calls={[(c['name'], c['args']) for c in m.tool_calls]}" if getattr(m, "tool_calls", None) else ""
        print(f"   {type(m).__name__:<13} {str(m.content)[:60]!r}{extra}")


# ---- 2) create_agent: model + tools (+ system_prompt). It runs the ReAct loop for you and returns the message list.
print("\n[2] create_agent - the loop is built in")
model = scripted([tool_call("calculate_emi", {"principal": 500000, "annual_rate_pct": 12, "months": 24}),
                  AIMessage(content="Your EMI is 23,536.74 rupees.")])
agent = create_agent(model, [lookup_policy, calculate_emi], system_prompt="You are a careful bank assistant.")
res = agent.invoke({"messages": [HumanMessage("EMI for 5,00,000 at 12% for 24 months?")]})
show(res)
assert [type(m).__name__ for m in res["messages"]] == ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"]
assert res["messages"][2].content == "23536.74"

# ---- 3) Middleware: hooks around the model/tool calls. Order of list = order of wrapping.
print("\n[3a] ToolCallLimitMiddleware - cap tool calls per run (cost / runaway guard)")
loop_model = scripted([tool_call("lookup_policy", {"topic": "fees"}, id=str(i)) for i in range(10)] + [AIMessage(content="end")])
guarded = create_agent(loop_model, [lookup_policy], middleware=[ToolCallLimitMiddleware(run_limit=2, exit_behavior="end")])
res = guarded.invoke({"messages": [HumanMessage("fees?")]})
print("   final message:", res["messages"][-1].content)
assert "limit" in res["messages"][-1].content.lower()

print("\n[3b] @wrap_tool_call - turn tool exceptions into observations the model can react to")
@tool
def flaky(q: str) -> str:
    """A tool that always fails."""
    raise RuntimeError("backend down")

@wrap_tool_call
def safe_tools(request, handler):
    try:
        return handler(request)
    except Exception as e:                                   # never let one tool crash the whole run
        return ToolMessage(content=f"Tool error: {e}. Try another approach or tell the user.", tool_call_id=request.tool_call["id"])

m = scripted([tool_call("flaky", {"q": "x"}), AIMessage(content="The service is down; please retry later.")])
res = create_agent(m, [flaky], middleware=[safe_tools]).invoke({"messages": [HumanMessage("use the tool")]})
show(res)
assert res["messages"][2].content.startswith("Tool error: backend down")

print("\n[3c] HumanInTheLoopMiddleware - pause BEFORE a risky tool; resume with a decision (needs a checkpointer)")
bt.reset_ledger()
def risky_agent():
    m = scripted([tool_call("transfer_funds", {"from_account": "ACC-1001", "to_account": "ACC-2002", "amount": 50000}),
                  AIMessage(content="Handled.")])
    return create_agent(m, [transfer_funds], checkpointer=InMemorySaver(),
                        middleware=[HumanInTheLoopMiddleware(interrupt_on={"transfer_funds": True})])
a = risky_agent(); cfg = {"configurable": {"thread_id": "approval-1"}}
r = a.invoke({"messages": [HumanMessage("send 50000 to ACC-2002")]}, cfg)
req = r["__interrupt__"][0].value["action_requests"][0]
print("   paused for approval:", req["name"], req["args"], "| allowed:", r["__interrupt__"][0].value["review_configs"][0]["allowed_decisions"])
assert bt.ACCOUNTS["ACC-1001"] == 150_000.0                  # nothing executed while paused
r = a.invoke(Command(resume={"decisions": [{"type": "approve"}]}), cfg)
print("   after approve, balance:", bt.ACCOUNTS["ACC-1001"]); assert bt.ACCOUNTS["ACC-1001"] == 100_000.0

bt.reset_ledger(); a = risky_agent(); cfg = {"configurable": {"thread_id": "approval-2"}}
a.invoke({"messages": [HumanMessage("send 50000 to ACC-2002")]}, cfg)
r = a.invoke(Command(resume={"decisions": [{"type": "reject", "message": "Amount exceeds today's limit."}]}), cfg)
print("   after reject, balance:", bt.ACCOUNTS["ACC-1001"], "| tool message:", r["messages"][-2].content[:50])
assert bt.ACCOUNTS["ACC-1001"] == 150_000.0                  # rejected -> money never moved

print("\n[3d] TodoListMiddleware - gives the agent a write_todos planning tool; the plan lives in state['todos']")
todos = [{"content": "Look up foreclosure policy", "status": "in_progress"}, {"content": "Compute EMI", "status": "pending"}]
m = scripted([tool_call("write_todos", {"todos": todos}), AIMessage(content="Plan recorded; starting with the policy.")])
res = create_agent(m, [], middleware=[TodoListMiddleware()]).invoke({"messages": [HumanMessage("plan my day")]})
print("   state['todos']:", res["todos"])
assert [t["status"] for t in res["todos"]] == ["in_progress", "pending"]

print("\n[3e] response_format - typed final answer in result['structured_response']")
class PolicyAnswer(BaseModel):
    amount: int
    source: str
m = scripted([tool_call("PolicyAnswer", {"amount": 200000, "source": "fund_transfer_limits.md"}, id="s1")])
res = create_agent(m, [], response_format=PolicyAnswer).invoke({"messages": [HumanMessage("RTGS minimum?")]})
print("   ", res["structured_response"])
assert res["structured_response"] == PolicyAnswer(amount=200000, source="fund_transfer_limits.md")

bt.reset_ledger()
print("\nOK")
