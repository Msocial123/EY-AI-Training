"""Day 25 - Offline stand-in for an LLM so Microsoft Agent Framework (MAF) code can run without any API key.

`ScriptedClient` is a real MAF chat client (BaseChatClient + FunctionInvocationLayer), so the Agent's genuine
tool-calling loop runs. Only the *model decision* is scripted. This proves the plumbing (tools, orchestration,
routing), NOT model quality.
"""
from __future__ import annotations
from typing import Callable, Sequence
from agent_framework import Agent, BaseChatClient, ChatResponse, Content, FunctionInvocationLayer, Message


class ScriptedClient(FunctionInvocationLayer, BaseChatClient):
    """policy(messages, tool_names) -> list[Content]   (return Content.from_function_call(...) to call a tool)"""

    def __init__(self, policy: Callable[[list[Message], list[str]], Sequence[Content]]):
        super().__init__()
        self.policy = policy
        self.model_calls = 0

    def _inner_get_response(self, *, messages, stream, options, **kwargs):
        if stream:
            raise NotImplementedError("the scripted client does not stream")
        self.model_calls += 1
        names = [getattr(t, "name", str(t)) for t in (options.get("tools") or [])]
        contents = list(self.policy(list(messages), names))
        resp = ChatResponse(messages=[Message(role="assistant", contents=contents)])

        async def _co():
            return resp
        return _co()


def text(s: str) -> list[Content]:
    return [Content.from_text(s)]


def call(name: str, **arguments) -> list[Content]:
    return [Content.from_function_call(call_id=f"call-{name}", name=name, arguments=arguments)]


def make_agent(name: str, policy, instructions: str | None = None, **kw) -> Agent:
    # handoff workflows require this flag on every participant (MAF raises ValueError otherwise)
    return Agent(ScriptedClient(policy), instructions or f"You are {name}.", name=name,
                 require_per_service_call_history_persistence=True, **kw)


def last_user_text(messages) -> str:
    return [m.text for m in messages if m.role == "user"][-1]


def last_text(messages) -> str:
    return messages[-1].text or ""
