"""
Day 24 - Demo 5: the ReAct loop built by hand as a LangGraph - agent node, ToolNode, tools_condition, error handling,
and conversation memory via a checkpointer. The "model" is a RULE-BASED stand-in (reads the full message history).
In production replace `policy_brain(...)` with `init_chat_model(...).bind_tools(tools).invoke(...)`.

    python 05_langgraph_react_with_memory.py
"""
from langchain.tools import tool
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

import bank_tools as bt
from scripted_chat import policy_brain


@tool
def lookup_policy(topic: str) -> str:
    """Find bank policy text by a topic keyword such as rtgs, imps, foreclosure, dormant or card."""
    return bt.lookup_policy(topic)


tools = [lookup_policy]


def agent(state: MessagesState) -> dict:
    """The decide step. MessagesState has one key, `messages`, with the add_messages reducer (append / dedupe by id)."""
    return {"messages": [policy_brain(state["messages"])]}


builder = StateGraph(MessagesState)
builder.add_node("agent", agent)
builder.add_node("tools", ToolNode(tools, handle_tool_errors=True))     # runs every tool call in the last AIMessage; errors -> ToolMessage
builder.add_edge(START, "agent")
builder.add_conditional_edges("agent", tools_condition)                # tool_calls present -> "tools", else END
builder.add_edge("tools", "agent")                                      # observe -> decide again  (this edge makes it a LOOP)
app = builder.compile(checkpointer=InMemorySaver())

edges = [l.strip() for l in app.get_graph().draw_mermaid().splitlines() if "->" in l]
print("graph edges:", edges)

cfg = {"configurable": {"thread_id": "customer-42"}}
out = app.invoke({"messages": [HumanMessage("What is the RTGS minimum?")]}, cfg)
print("\nturn 1 trace:")
for m in out["messages"]:
    extra = f" tool_calls={[c['name'] for c in m.tool_calls]}" if getattr(m, "tool_calls", None) else ""
    print(f"  {type(m).__name__:<13}{str(m.content)[:75]!r}{extra}")
assert [type(m).__name__ for m in out["messages"]] == ["HumanMessage", "AIMessage", "ToolMessage", "AIMessage"]
assert "2,00,000" in out["messages"][-1].content

# memory: same thread_id -> the model sees earlier turns; different thread -> fresh conversation
out = app.invoke({"messages": [HumanMessage("what did I ask first?")]}, cfg)
print("\nturn 2 (same thread):", out["messages"][-1].content)
assert "RTGS minimum" in out["messages"][-1].content
other = app.invoke({"messages": [HumanMessage("what did I ask first?")]}, {"configurable": {"thread_id": "customer-43"}})
print("new thread         :", other["messages"][-1].content, "<- its OWN first question, no memory of customer-42")
assert "what did i ask first" in other["messages"][-1].content.lower()

# a failing tool does not crash the graph: ToolNode converts the exception into a ToolMessage with status="error"
@tool
def broken(topic: str) -> str:
    """Always fails."""
    raise ValueError("backend down")

solo = StateGraph(MessagesState)                                          # a ToolNode needs graph runtime: wrap it in a one-node graph to test it
solo.add_node("tools", ToolNode([broken], handle_tool_errors=True)); solo.add_edge(START, "tools"); solo.add_edge("tools", END)
msg = AIMessage(content="", tool_calls=[{"name": "broken", "args": {"topic": "x"}, "id": "c1"}])
res = solo.compile().invoke({"messages": [msg]})["messages"][-1]
print("\ntool error ->", res.status, "|", res.content.strip()[:60])
assert isinstance(res, ToolMessage) and res.status == "error"

# inspect the saved state of a thread (this is what a UI or an auditor would read)
state = app.get_state(cfg)
print("\nsaved messages in thread customer-42:", len(state.values["messages"]), "| next:", state.next)
assert len(state.values["messages"]) == 6 and state.next == ()
print("OK")
