"""Day 24 - three planning loops, from scratch, run on the SAME task with SCRIPTED planners so the structural
differences (LLM calls, tool calls, recovery) are visible and reproducible. Scripted = no real reasoning, no latency claims.

 1. ReAct              : think -> act -> observe, one decision per LLM call (adaptive)
 2. Plan-and-Execute   : one LLM call writes the whole plan, tools run WITHOUT the LLM, one call synthesises; replan on failure
 3. Reflexion / critic : draft -> verifiable critic -> revise, until the critic passes or rounds run out
"""
from __future__ import annotations

from dataclasses import dataclass, field

import bank_tools as bt
from agent_core import ScriptedLLM, Tool, ToolRegistry, run_agent

TOOLS = ToolRegistry([Tool("lookup_policy", bt.lookup_policy, "policy text by keyword"),
                      Tool("calculate_emi", bt.calculate_emi, "EMI for principal, annual_rate_pct, months")])
TASK = ("Customer has a 5,00,000 loan at 12% for 24 months. What is the EMI, and is there a penalty "
        "if they foreclose a FLOATING rate loan early?")


@dataclass
class Outcome:
    pattern: str
    answer: str
    llm_calls: int
    tool_calls: int
    notes: list[str] = field(default_factory=list)


def critic(answer: str) -> list[str]:
    """Verifiable check (code, not an LLM): the answer must contain the exact EMI and the floating-rate fact."""
    problems = []
    emi = f"{bt.calculate_emi(500000, 12, 24):,.2f}"
    if emi not in answer:
        problems.append(f"missing exact EMI {emi}")
    if "no prepayment penalty" not in answer.lower() and "no penalty" not in answer.lower():
        problems.append("missing floating-rate penalty statement")
    return problems


# ---------------------------------------------------------------- 1. ReAct
def react() -> Outcome:
    llm = ScriptedLLM([
        {"thought": "need EMI first", "action": "calculate_emi", "args": {"principal": 500000, "annual_rate_pct": 12, "months": 24}},
        {"thought": "now the foreclosure rule", "action": "lookup_policy", "args": {"topic": "foreclosure"}},
        {"action": "final", "answer": "EMI is 23,536.74 per month. Floating rate loans have no prepayment penalty."}])
    r = run_agent(llm, TOOLS, TASK)
    assert r.status == "final"
    return Outcome("ReAct", r.answer, r.llm_calls, len(r.steps), ["each step decided after seeing the last observation"])


# ---------------------------------------------------------------- 2. Plan-and-Execute (+ replan)
def plan_and_execute(planner_script: list, replans_allowed: int = 1) -> Outcome:
    """planner_script items: a plan (list of {tool,args}) for plan/replan calls, then a final-answer string."""
    llm_calls, tool_calls, notes = 0, 0, []
    plan = planner_script[0]; llm_calls += 1; idx = 1
    results, replans = {}, 0
    while True:
        failed = None
        for n, step in enumerate(plan):                                   # EXECUTE: pure code, no LLM involved
            tool_calls += 1
            try:
                results[n] = TOOLS.call(step["tool"], step["args"])
            except Exception as e:
                failed = (n, str(e)); notes.append(f"step {n} failed: {e}"); break
        if failed is None:
            break
        if replans >= replans_allowed:
            return Outcome("Plan-and-Execute", "FAILED", llm_calls, tool_calls, notes + ["replan budget exhausted"])
        plan = planner_script[idx]; idx += 1; llm_calls += 1; replans += 1   # REPLAN: one more LLM call with the failure in context
        results = {}; notes.append("replanned")
    answer = planner_script[idx]; llm_calls += 1                          # SYNTHESISE from tool results (scripted here)
    return Outcome("Plan-and-Execute", answer, llm_calls, tool_calls, notes)


# ---------------------------------------------------------------- 3. Reflexion / critic loop
def reflexion(drafts: list[str], max_rounds: int = 3) -> Outcome:
    notes, llm_calls = [], 0
    for rnd, draft in enumerate(drafts[:max_rounds], start=1):
        llm_calls += 1                                                    # writer call (draft or revision)
        problems = critic(draft)                                          # critic is code: free and deterministic
        notes.append(f"round {rnd}: {'PASS' if not problems else 'FAIL ' + '; '.join(problems)}")
        if not problems:
            return Outcome("Reflexion", draft, llm_calls, 0, notes)
    return Outcome("Reflexion", drafts[min(len(drafts), max_rounds) - 1], llm_calls, 0, notes + ["max rounds reached"])
