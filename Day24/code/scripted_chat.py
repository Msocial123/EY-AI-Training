"""Day 24 - offline chat-model stand-ins for LangChain/LangGraph demos. NOT language models: they replay pre-written
messages (ScriptedChat) or apply simple rules to the message history (policy_brain), so framework behaviour can be
tested without an API key. Swap for a real model with init_chat_model(...) - see 07_live_model_example.py."""
from __future__ import annotations

from typing import Iterable

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage


class ScriptedChat(GenericFakeChatModel):
    """Replays the given AIMessages in order. bind_tools() is a no-op (the script already contains the tool calls)."""
    def bind_tools(self, tools, **kwargs):
        return self


def scripted(messages: Iterable[AIMessage]) -> ScriptedChat:
    return ScriptedChat(messages=iter(list(messages)))


def tool_call(name: str, args: dict, id: str = "call_1") -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": id}])


def policy_brain(messages: list[BaseMessage]) -> AIMessage:
    """Rule-based 'model' that reads the WHOLE history, like a real model would:
       - last message is a tool result  -> compose the final answer from it
       - user asks about RTGS/foreclosure/dormant -> call lookup_policy
       - user asks what they asked first -> answer from earlier HumanMessages (shows memory)"""
    last = messages[-1]
    if isinstance(last, ToolMessage):
        return AIMessage(content=f"Based on the policy: {last.content}")
    text = str(last.content).lower()
    if "what did i ask first" in text:
        humans = [str(m.content) for m in messages if isinstance(m, HumanMessage)]
        return AIMessage(content=f"Your first question was: {humans[0]!r}")
    for key in ("rtgs", "foreclosure", "dormant", "card", "imps"):
        if key in text:
            return AIMessage(content="", tool_calls=[{"name": "lookup_policy", "args": {"topic": key}, "id": f"c-{key}"}])
    return AIMessage(content="I can help with RTGS, IMPS, foreclosure, dormant accounts and card questions.")
