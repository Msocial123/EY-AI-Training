"""Day 25 - A small MCP server for the fictional bank (mcp 2.x).

NOTE (breaking change): in the Python SDK `mcp` 2.x the old `mcp.server.fastmcp.FastMCP`
class was renamed to `mcp.server.mcpserver.MCPServer`. Old tutorials that import FastMCP fail on 2.x.
If you must keep v1 code, pin `mcp<2`.

Run it:
    python mcp_bank_server.py            # stdio transport (default; a client launches it as a subprocess)
    python mcp_bank_server.py http       # streamable HTTP on http://127.0.0.1:8765/mcp
"""
from __future__ import annotations
import sys
from mcp.server.mcpserver import MCPServer
import bank_tools as bt

server = MCPServer(
    "bank-tools",
    instructions="Read-only banking helpers: EMI maths, policy lookup, balance check. No money movement is exposed.",
)


@server.tool()
def calculate_emi(principal: float, annual_rate_pct: float, months: int) -> float:
    """Reducing-balance EMI for a loan. Example: 500000 at 12 percent for 24 months."""
    return bt.calculate_emi(principal, annual_rate_pct, months)


@server.tool()
def lookup_policy(topic: str) -> str:
    """Look up a bank policy by keyword (rtgs, imps, foreclosure, dormant, card)."""
    return bt.lookup_policy(topic)


@server.tool()
def check_balance(account_id: str) -> float:
    """Balance of an account. Raises for an unknown account (the client sees is_error=True)."""
    return bt.check_balance(account_id)


@server.resource("policy://{topic}")
def policy_resource(topic: str) -> str:
    """A policy exposed as a *resource* (data the application can load as context)."""
    return bt.lookup_policy(topic)


@server.prompt()
def loan_review(principal: float, months: int) -> str:
    """A reusable prompt template the user can pick from a menu."""
    return (f"Review a loan of {principal:,.0f} over {months} months. "
            "Use calculate_emi, then check the foreclosure policy, then summarise in 3 lines.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "http":
        import uvicorn
        uvicorn.run(server.streamable_http_app(), host="127.0.0.1", port=8765, log_level="warning")
    else:
        server.run("stdio")
