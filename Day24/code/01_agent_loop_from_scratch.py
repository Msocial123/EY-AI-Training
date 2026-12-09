"""
Day 24 - Demo 1: the agent lifecycle and loop, from scratch. No framework, no API key.
Six scenarios prove the behaviours production agents need: success, tool-error recovery, unknown tool, loop guard,
step budget, escalation. The "LLM" is SCRIPTED (it does not reason) so the loop mechanics are deterministic.

    python 01_agent_loop_from_scratch.py
"""
import bank_tools as bt
from agent_core import RunResult, ScriptedLLM, Tool, ToolRegistry, run_agent

reg = ToolRegistry([
    Tool("lookup_policy", bt.lookup_policy, "find bank policy text by topic keyword"),
    Tool("calculate_emi", bt.calculate_emi, "monthly EMI for principal, annual_rate_pct, months"),
    Tool("transfer_funds", bt.transfer_funds, "move money between accounts"),
])


def show(title: str, r: RunResult) -> None:
    print(f"\n== {title}\n   status={r.status}  llm_calls={r.llm_calls}  tool_steps={len(r.steps)}")
    for s in r.steps:
        print(f"   step {s.i}: {s.action}({s.args}) -> {s.observation[:70]}")
    if r.answer: print("   answer:", r.answer)


# A) happy path: decide -> act -> observe -> final
llm = ScriptedLLM([{"thought": "need the policy", "action": "lookup_policy", "args": {"topic": "rtgs"}},
                   {"action": "final", "answer": "RTGS minimum is 2,00,000 rupees."}])
r = run_agent(llm, reg, "What is the RTGS minimum?"); show("A) happy path", r)
assert r.status == "final" and r.llm_calls == 2 and "2,00,000" in r.answer
assert "Observation: RTGS minimum amount is 2,00,000" in llm.seen[1][-1]["content"]        # the observation was fed back to the model

# B) tool error -> model sees ERROR -> corrects itself
llm = ScriptedLLM([{"action": "calculate_emi", "args": {"principal": "500000", "annual_rate_pct": 12, "months": 24}},   # wrong type
                   {"action": "calculate_emi", "args": {"principal": 500000, "annual_rate_pct": 12, "months": 24}},
                   {"action": "final", "answer": "EMI is 23,536.74"}])
r = run_agent(llm, reg, "EMI?"); show("B) tool error then recovery", r)
assert r.steps[0].observation.startswith("ERROR: argument principal must be float")
assert r.status == "final" and r.steps[1].observation == "23536.74"

# C) unknown tool -> error lists valid tools
llm = ScriptedLLM([{"action": "delete_database", "args": {}}, {"action": "escalate", "answer": "cannot do that"}])
r = run_agent(llm, reg, "do something odd"); show("C) unknown tool + escalate", r)
assert "unknown tool 'delete_database'" in r.steps[0].observation and r.status == "escalated"

# D) loop guard: the model repeats the identical call forever
llm = ScriptedLLM([{"action": "lookup_policy", "args": {"topic": "fees"}}])           # script repeats its last item
r = run_agent(llm, reg, "fees?", max_steps=10, max_repeats=2); show("D) loop detected", r)
assert r.status == "loop_detected" and len(r.steps) == 2

# E) step budget: different calls every time, never finishes
llm = ScriptedLLM([{"action": "lookup_policy", "args": {"topic": f"t{i}"}} for i in range(20)])
r = run_agent(llm, reg, "search forever", max_steps=4); show("E) max_steps", r)
assert r.status == "max_steps" and r.llm_calls == 4

# F) LLM-call budget (cost cap) stops before max_steps
llm = ScriptedLLM([{"action": "lookup_policy", "args": {"topic": f"t{i}"}} for i in range(20)])
r = run_agent(llm, reg, "x", max_steps=10, max_llm_calls=3); show("F) budget", r)
assert r.status == "budget" and r.llm_calls == 3

# G) side-effect tool without a guard moves money - why Demo 4/5 add human approval
bt.reset_ledger()
llm = ScriptedLLM([{"action": "transfer_funds", "args": {"from_account": "ACC-1001", "to_account": "ACC-2002", "amount": 50000}},
                   {"action": "final", "answer": "done"}])
run_agent(llm, reg, "send 50000")
print("\nG) unguarded transfer executed immediately: ACC-1001 balance =", bt.ACCOUNTS["ACC-1001"])
assert bt.ACCOUNTS["ACC-1001"] == 100_000.0
bt.reset_ledger()
print("\nOK")
