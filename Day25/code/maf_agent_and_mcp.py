"""Day 25 - MAF: one Agent with Python tools, then the SAME agent using our MCP server's tools."""
from __future__ import annotations
import asyncio, os, sys
from agent_framework import MCPStdioTool, tool
import bank_tools as bt
from maf_scripted import make_agent, text, call

HERE = os.path.dirname(os.path.abspath(__file__))


@tool(approval_mode="never_require")
def emi(principal: float, annual_rate_pct: float, months: int) -> float:
    """Reducing-balance EMI for a loan."""
    return bt.calculate_emi(principal, annual_rate_pct, months)


def loan_policy(messages, tools):
    if not any(m.role == "tool" for m in messages):                     # step 1: ask for the tool
        return call("emi", principal=500000, annual_rate_pct=12, months=24)
    result = [m for m in messages if m.role == "tool"][-1].contents[0].result   # step 2: answer from tool result
    return text(f"Your EMI is {result}.")


async def with_python_tool():
    agent = make_agent("loan", loan_policy, tools=[emi])
    r = await agent.run("EMI for 5 lakh at 12% for 24 months?")
    print("python tool  ->", r.text)
    return r.text


async def with_mcp_tool():
    def policy(messages, tools):
        if not any(m.role == "tool" for m in messages):
            return call("calculate_emi", principal=500000, annual_rate_pct=12, months=24)   # name comes from the MCP server
        return text(f"MCP says EMI is {[m for m in messages if m.role == 'tool'][-1].contents[0].result}.")
    mcp = MCPStdioTool(name="bank", command=sys.executable, args=[os.path.join(HERE, "mcp_bank_server.py")])
    async with mcp:                                                     # starts the subprocess, lists its tools
        print("mcp tools     ->", [f.name for f in mcp.functions])
        agent = make_agent("loan", policy, tools=[mcp])
        r = await agent.run("EMI for 5 lakh at 12% for 24 months?")
        print("mcp tool     ->", r.text)
        return r.text

if __name__ == "__main__":
    asyncio.run(with_python_tool())
    asyncio.run(with_mcp_tool())
