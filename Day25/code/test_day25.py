"""Day 25 tests - everything runs offline. Run: pytest -q"""
import asyncio, os, sys, tempfile
import pytest
import bank_tools as bt
import multi_agent_patterns as mp

HERE = os.path.dirname(os.path.abspath(__file__))
run = asyncio.run


# ---------- from-scratch patterns ----------
def test_supervisor_routes_and_respects_budget():
    w = {"loan": mp.loan_agent, "policy": mp.policy_agent, "account": mp.account_agent}
    out = mp.supervisor("EMI and rtgs policy and balance", w, max_steps=2)
    assert len(out["trace"]) == 2 and set(out["results"]) == {"loan", "policy"}

def test_handoff_ends_and_detects_pingpong():
    ok = {"a": lambda t: ("x", "b"), "b": lambda t: ("done", None)}
    assert mp.handoff("q", ok, "a") == ("done", ["a", "b"])
    loop = {"a": lambda t: ("x", "b"), "b": lambda t: ("y", "a")}
    with pytest.raises(RuntimeError):
        mp.handoff("q", loop, "a", max_hops=4)

def test_pipeline_chains_outputs():
    s1 = mp.Agent("s1", lambda t, s: t + "+1"); s2 = mp.Agent("s2", lambda t, s: t + "+2")
    assert mp.pipeline("x", [s1, s2]) == ["x+1", "x+1+2"]

def test_fan_out_isolates_failure():
    def boom(t, s): raise ValueError("bad")
    res = run(mp.fan_out_fan_in("rtgs", [mp.policy_agent, mp.Agent("bad", boom)], lambda d: d))
    assert res["bad"].startswith("ERROR") and "RTGS" in res["policy"]

def test_maker_checker_approves_or_escalates():
    mk = lambda t, fb: "v1" if fb is None else "v2"
    approved, hist = mp.maker_checker("t", mk, lambda d: None if d == "v2" else "fix", max_rounds=3)
    assert approved == "v2" and len(hist) == 2
    never, hist = mp.maker_checker("t", mk, lambda d: "always no", max_rounds=2)
    assert never is None and len(hist) == 2

def test_blackboard_logs_conflicts():
    bb = mp.Blackboard(); bb.write("a", "k", 1); bb.write("b", "k", 2)
    assert bb.log[-1] == ("b", "k", "OVERWRITE") and bb.read("k") == 2

def test_agent_as_tool_has_name():
    t = mp.as_tool(mp.policy_agent)
    assert t.__name__ == "ask_policy" and "RTGS" in t("rtgs")


# ---------- MCP ----------
def test_mcp_in_memory_roundtrip_and_error_flag():
    from mcp.client import Client
    from mcp_bank_server import server
    async def go():
        async with Client(server) as c:
            names = [t.name for t in (await c.list_tools()).tools]
            ok = await c.call_tool("calculate_emi", {"principal": 500000, "annual_rate_pct": 12, "months": 24})
            bad = await c.call_tool("check_balance", {"account_id": "NOPE"})
            res = await c.read_resource("policy://rtgs")
            return names, ok, bad, res
    names, ok, bad, res = run(go())
    assert {"calculate_emi", "lookup_policy", "check_balance"} <= set(names)
    assert ok.structured_content == {"result": 23536.74} and ok.is_error is False
    assert bad.is_error is True
    assert "2,00,000" in res.contents[0].text

def test_mcp_stdio_subprocess():
    from mcp.client import Client
    from mcp import StdioServerParameters
    async def go():
        p = StdioServerParameters(command=sys.executable, args=[os.path.join(HERE, "mcp_bank_server.py")], cwd=HERE)
        async with Client(p) as c:
            return (await c.call_tool("lookup_policy", {"topic": "imps"})).content[0].text
    assert "5,00,000" in run(go())

def test_old_fastmcp_import_is_gone():
    with pytest.raises(Exception):
        from mcp.server.fastmcp import FastMCP  # noqa: F401


# ---------- MAF ----------
def test_maf_agent_runs_tool_loop():
    import maf_agent_and_mcp as m
    assert "23536.74" in run(m.with_python_tool())

def test_maf_agent_uses_mcp_tools():
    import maf_agent_and_mcp as m
    assert "23536.74" in run(m.with_mcp_tool())

def test_maf_sequential_passes_baton():
    import maf_orchestrations as o
    assert run(o.sequential()) == "APPROVED: DRAFT using [FACTS about: RTGS limits]"

def test_maf_concurrent_default_and_custom_aggregator():
    import maf_orchestrations as o
    default, custom = run(o.concurrent())
    assert "legal: compliant" in default and "risk=risk: low" in custom

def test_maf_group_chat_stops_at_max_rounds():
    import maf_orchestrations as o
    turns = run(o.group_chat())
    assert [w for w, _ in turns[:4]] == ["analyst", "critic", "analyst", "critic"]
    assert turns[-1][0] == "group_chat_orchestrator"

def test_maf_handoff_reaches_billing():
    import maf_orchestrations as o
    assert any("invoice corrected" in t for t in run(o.handoff()))

def test_maf_workflow_fan_out_fan_in_and_resume():
    import maf_workflow_graph as g
    with tempfile.TemporaryDirectory() as d:
        out = run(g.resume_from_iteration(d, 1))
    assert out and "EMI=23536.74" in out[0] and "POLICY=" in out[0]


# ---------- Foundry (offline payloads only) ----------
def test_foundry_create_version_payload():
    import foundry_agent_service as f
    p = f.offline_create_version_payload()
    assert p["method"] == "POST" and p["url"].split("?")[0].endswith("/agents/router/versions")
    d = p["body"]["definition"]
    assert d["kind"] == "prompt" and {t["type"] for t in d["tools"]} == {"mcp", "a2a"}

def test_foundry_response_references_agent():
    import foundry_agent_service as f, json
    calls = f.offline_conversation_and_response_payload()
    assert calls[0][1].endswith("/conversations")
    assert json.loads(calls[1][2])["agent_reference"]["name"] == "router"
