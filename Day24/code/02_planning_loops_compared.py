"""
Day 24 - Demo 2: ReAct vs Plan-and-Execute vs Reflexion on the same task, plus a failure-and-replan case.
Planners are SCRIPTED; tools and the critic are REAL code. Counts of LLM/tool calls are structural facts about each
pattern, not benchmarks of speed or quality with a real model.

    python 02_planning_loops_compared.py
"""
import bank_tools as bt
from planning_patterns import TASK, critic, plan_and_execute, react, reflexion

EMI = f"{bt.calculate_emi(500000, 12, 24):,.2f}"
print("task:", TASK)
print("ground truth EMI (computed by the tool, not the model):", EMI)
assert EMI == "23,536.74"
GOOD = f"EMI is {EMI} per month. Floating rate loans have no prepayment penalty."

good_plan = [{"tool": "calculate_emi", "args": {"principal": 500000, "annual_rate_pct": 12, "months": 24}},
             {"tool": "lookup_policy", "args": {"topic": "foreclosure"}}]
bad_plan = [{"tool": "calculate_emi", "args": {"principal": 500000, "rate": 12, "months": 24}},      # wrong arg name -> will fail
            {"tool": "lookup_policy", "args": {"topic": "foreclosure"}}]

rows = [react(),
        plan_and_execute([good_plan, GOOD]),
        plan_and_execute([bad_plan, good_plan, GOOD]),                                              # failure -> replan -> success
        reflexion(["EMI is about 23,000.", "EMI is 23,536.74.", GOOD])]
rows[2].pattern = "Plan-and-Execute (1 failure, replan)"

print(f"\n{'pattern':<38}{'LLM calls':>10}{'tool calls':>11}  critic")
for o in rows:
    print(f"{o.pattern:<38}{o.llm_calls:>10}{o.tool_calls:>11}  {'PASS' if not critic(o.answer) else 'FAIL'}")
    for n in o.notes: print(f"{'':<4}- {n}")

react_o, pe_o, pe_replan_o, refl_o = rows
assert (react_o.llm_calls, react_o.tool_calls) == (3, 2)           # one LLM call per decision + the final answer
assert (pe_o.llm_calls, pe_o.tool_calls) == (2, 2)                 # plan once, run tools in code, synthesise once
assert (pe_replan_o.llm_calls, pe_replan_o.tool_calls) == (3, 3)   # extra planner call, and the first plan's failed step was a tool attempt
assert refl_o.llm_calls == 3 and refl_o.notes[0].startswith("round 1: FAIL") and refl_o.notes[2] == "round 3: PASS"
assert all(not critic(o.answer) for o in rows)

# a plan that keeps failing must stop, not loop
dead = plan_and_execute([bad_plan, bad_plan, "n/a"], replans_allowed=1)
print("\nreplan budget:", dead.answer, dead.notes[-1])
assert dead.answer == "FAILED"

print("""
When to use which (rules of thumb, not laws):
  ReAct              - unknown path, results change the next step, few steps. Cost grows with every step (full history re-sent).
  Plan-and-Execute   - path known up front, many cheap steps; fewer LLM calls; brittle if the world surprises it -> needs replan.
  Reflexion / critic - a verifiable quality bar exists (schema, numbers, policy rules); each round costs a call, so cap rounds.
  Combine them       - plan, execute each step with ReAct, critic at the end.
OK""")
