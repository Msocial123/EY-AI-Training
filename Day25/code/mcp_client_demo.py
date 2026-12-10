"""Day 25 - Talking to the MCP server three ways: in-memory, stdio subprocess, streamable HTTP."""
from __future__ import annotations
import asyncio, os, subprocess, sys, time
import httpx
from mcp.client import Client
from mcp import StdioServerParameters
from mcp_bank_server import server

HERE = os.path.dirname(os.path.abspath(__file__))


async def show(c: Client, label: str):
    tools = await c.list_tools()
    print(f"[{label}] protocol={c.protocol_version} tools={[t.name for t in tools.tools]}")
    r = await c.call_tool("calculate_emi", {"principal": 500000, "annual_rate_pct": 12, "months": 24})
    print(f"[{label}] emi -> {r.structured_content} is_error={r.is_error}")
    bad = await c.call_tool("check_balance", {"account_id": "NOPE"})
    print(f"[{label}] unknown account -> is_error={bad.is_error} text={bad.content[0].text[:60]!r}")
    res = await c.read_resource("policy://rtgs")
    print(f"[{label}] resource -> {res.contents[0].text[:50]!r}")
    p = await c.get_prompt("loan_review", {"principal": "500000", "months": "24"})
    print(f"[{label}] prompt -> {p.messages[0].content.text[:50]!r}")


async def main():
    async with Client(server) as c:                                    # 1) in-memory (best for tests)
        await show(c, "memory")
    params = StdioServerParameters(command=sys.executable, args=[os.path.join(HERE, "mcp_bank_server.py")], cwd=HERE)
    async with Client(params) as c:                                    # 2) stdio subprocess (local tools)
        await show(c, "stdio")
    proc = subprocess.Popen([sys.executable, os.path.join(HERE, "mcp_bank_server.py"), "http"], cwd=HERE)
    try:                                                               # 3) streamable HTTP (remote/shared)
        for _ in range(50):
            try:
                httpx.get("http://127.0.0.1:8765/", timeout=0.5); break
            except Exception: time.sleep(0.2)
        async with Client("http://127.0.0.1:8765/mcp") as c:
            await show(c, "http")
    finally:
        proc.terminate()

if __name__ == "__main__":
    asyncio.run(main())
