import subprocess
import sys

import pytest

import bank_tools as bt
from agent_core import ScriptedLLM, Tool, ToolError, ToolRegistry, run_agent

SCRIPTS = ["01_agent_loop_from_scratch.py", "02_planning_loops_compared.py", "03_langchain_agents.py",
           "04_langgraph_core_concepts.py", "05_langgraph_react_with_memory.py", "06_langgraph_plan_execute_replan.py"]


@pytest.mark.parametrize("script", SCRIPTS)
def test_demo_scripts_run_clean(script):
    p = subprocess.run([sys.executable, script], capture_output=True, text=True, timeout=120)
    assert p.returncode == 0, p.stderr[-800:]
    assert p.stdout.strip().endswith("OK")


def test_emi_formula():
    assert bt.calculate_emi(500000, 12, 24) == 23536.74
    assert bt.calculate_emi(120000, 0, 12) == 10000.0
    with pytest.raises(ValueError):
        bt.calculate_emi(0, 10, 12)


def test_registry_validates_before_executing():
    reg = ToolRegistry([Tool("emi", bt.calculate_emi, "x")])
    with pytest.raises(ToolError, match="unknown tool"):
        reg.call("nope", {})
    with pytest.raises(ToolError, match="missing"):
        reg.call("emi", {"principal": 1})
    with pytest.raises(ToolError, match="must be float"):
        reg.call("emi", {"principal": "1", "annual_rate_pct": 1, "months": 1})
    with pytest.raises(ToolError, match="must be int"):
        reg.call("emi", {"principal": 1, "annual_rate_pct": 1, "months": True})      # bool is not an int here


def test_loop_guard_and_budget():
    reg = ToolRegistry([Tool("lookup", bt.lookup_policy, "x")])
    same = ScriptedLLM([{"action": "lookup", "args": {"topic": "x"}}])
    assert run_agent(same, reg, "t", max_steps=20, max_repeats=1).status == "loop_detected"
    assert run_agent(same, reg, "t", max_steps=20, max_llm_calls=1).status == "budget"


def test_ledger_never_negative():
    bt.reset_ledger()
    with pytest.raises(ValueError):
        bt.transfer_funds("ACC-2002", "ACC-1001", 999_999)
    assert bt.ACCOUNTS["ACC-2002"] == 20_000.0
