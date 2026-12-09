"""Day 24 - the agent lifecycle and loop written from scratch (no framework), so every step is visible.

Lifecycle of ONE run:  receive task -> [ plan/decide -> act (tool) -> observe -> reflect/check stop ] x N -> finish
Stop reasons: final answer | escalate to human | max_steps | loop_detected | budget
"""
from __future__ import annotations

import inspect
import json
import typing
from dataclasses import dataclass, field
from typing import Any, Callable


class ToolError(Exception):
    """A recoverable tool failure: reported to the model as an observation, never crashes the loop."""


@dataclass
class Tool:
    name: str
    fn: Callable
    description: str

    @property
    def params(self) -> dict[str, type]:
        hints = typing.get_type_hints(self.fn)                      # resolves string annotations (from __future__ import annotations)
        return {n: hints.get(n, typing.Any) for n in inspect.signature(self.fn).parameters}


class ToolRegistry:
    def __init__(self, tools: list[Tool]):
        self.tools = {t.name: t for t in tools}

    def describe(self) -> str:
        return "\n".join(f"- {t.name}({', '.join(f'{n}: {getattr(a, '__name__', a)}' for n, a in t.params.items())}): {t.description}"
                         for t in self.tools.values())

    def call(self, name: str, args: dict) -> Any:
        if name not in self.tools:
            raise ToolError(f"unknown tool '{name}'. Available: {sorted(self.tools)}")
        tool = self.tools[name]
        missing = [p for p in tool.params if p not in args]
        extra = [a for a in args if a not in tool.params]
        if missing or extra:
            raise ToolError(f"bad arguments for {name}: missing={missing} unexpected={extra}")
        for p, expected in tool.params.items():                         # validate BEFORE executing (never trust model output)
            v = args[p]
            ok = {float: lambda x: isinstance(x, (int, float)) and not isinstance(x, bool),
                  int: lambda x: isinstance(x, int) and not isinstance(x, bool),
                  str: lambda x: isinstance(x, str)}.get(expected, lambda x: True)(v)
            if not ok:
                raise ToolError(f"argument {p} must be {expected.__name__}, got {type(v).__name__}")
        try:
            return tool.fn(**args)
        except Exception as e:                                            # tool crashed -> observation, not a crash
            raise ToolError(f"{name} failed: {e}") from e


@dataclass
class Step:
    i: int
    thought: str
    action: str
    args: dict
    observation: str


@dataclass
class RunResult:
    status: str
    answer: str | None
    steps: list[Step] = field(default_factory=list)
    llm_calls: int = 0


SYSTEM = """You are a bank operations agent. Use tools to answer. Reply ONLY with JSON:
{"thought": "...", "action": "<tool name> | final | escalate", "args": {...}} ; for final use {"action":"final","answer":"..."}.
Tools:\n{tools}"""


def run_agent(llm: Callable[[list[dict]], dict], registry: ToolRegistry, task: str, *, max_steps: int = 6,
              max_repeats: int = 2, max_llm_calls: int | None = None) -> RunResult:
    """llm(messages) -> {"thought","action","args"|"answer"}. Returns a RunResult with the full trace."""
    messages = [{"role": "system", "content": SYSTEM.replace("{tools}", registry.describe())},
                {"role": "user", "content": task}]
    res = RunResult(status="max_steps", answer=None)
    seen: dict[str, int] = {}
    for i in range(1, max_steps + 1):
        if max_llm_calls is not None and res.llm_calls >= max_llm_calls:
            res.status = "budget"; return res
        decision = llm(messages)                                          # PLAN / DECIDE
        res.llm_calls += 1
        action = decision.get("action", "")
        if action == "final":                                             # STOP: done
            res.status, res.answer = "final", decision.get("answer", "")
            return res
        if action == "escalate":                                          # STOP: hand over to a human
            res.status, res.answer = "escalated", decision.get("answer", "needs human review")
            return res
        args = decision.get("args", {})
        sig = f"{action}:{json.dumps(args, sort_keys=True)}"              # LOOP GUARD: identical call repeated
        seen[sig] = seen.get(sig, 0) + 1
        if seen[sig] > max_repeats:
            res.status = "loop_detected"; return res
        try:                                                              # ACT
            obs = str(registry.call(action, args))
        except ToolError as e:
            obs = f"ERROR: {e}"                                           # OBSERVE the failure so the model can self-correct
        res.steps.append(Step(i, decision.get("thought", ""), action, args, obs))
        messages.append({"role": "assistant", "content": json.dumps(decision)})   # keep the transcript: this IS the agent's memory
        messages.append({"role": "user", "content": f"Observation: {obs}"})
    return res                                                            # STOP: ran out of steps


class ScriptedLLM:
    """Deterministic stand-in for a model: returns pre-written decisions in order and records the messages it was shown.
    It does NOT reason - it lets us test the LOOP (tool errors, guards, termination) reproducibly."""
    def __init__(self, decisions: list[dict]):
        self.decisions, self.seen = list(decisions), []

    def __call__(self, messages):
        self.seen.append([dict(m) for m in messages])
        return self.decisions[min(len(self.seen) - 1, len(self.decisions) - 1)]   # repeat the last one if script runs out
