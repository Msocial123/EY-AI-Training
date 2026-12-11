"""Day 26 - LangGraph's two memory layers, run offline (no model).
  * Checkpointer  = SHORT-TERM memory: state of ONE conversation thread (thread_id).
  * Store         = LONG-TERM memory: facts shared ACROSS threads, addressed by (namespace, key).
In production swap InMemorySaver / InMemoryStore for database-backed ones (Postgres, Redis packages)."""
from __future__ import annotations
from typing import Annotated
from typing_extensions import TypedDict
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.store.memory import InMemoryStore


class State(TypedDict):
    messages: Annotated[list, add_messages]        # reducer: new messages are APPENDED, not overwritten


def build():
    def bot(state: State):
        n = len([m for m in state["messages"] if m.type == "human"])
        return {"messages": [("ai", f"I have seen {n} human message(s) in this thread.")]}
    g = StateGraph(State)
    g.add_node("bot", bot); g.add_edge(START, "bot"); g.add_edge("bot", END)
    return g.compile(checkpointer=InMemorySaver())


def demo():
    app = build()
    t1 = {"configurable": {"thread_id": "alice-1"}}
    t2 = {"configurable": {"thread_id": "alice-2"}}
    a = app.invoke({"messages": [("human", "hi")]}, t1)["messages"][-1].content
    b = app.invoke({"messages": [("human", "again")]}, t1)["messages"][-1].content     # same thread -> remembers
    c = app.invoke({"messages": [("human", "hello")]}, t2)["messages"][-1].content     # new thread -> fresh
    print("thread 1:", a, "|", b); print("thread 2:", c)

    store = InMemoryStore()
    ns = ("customers", "alice", "profile")          # namespace tuple = folder path
    store.put(ns, "pref-language", {"value": "Hindi", "source": "stated"})
    store.put(ns, "pref-channel", {"value": "email", "source": "stated"})
    print("get:", store.get(ns, "pref-language").value)
    print("search:", sorted(i.key for i in store.search(ns)))
    print("filter:", [i.key for i in store.search(ns, filter={"value": "email"})])
    return a, b, c


if __name__ == "__main__":
    demo()
