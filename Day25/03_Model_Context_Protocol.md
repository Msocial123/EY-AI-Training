# 03 - Model Context Protocol (MCP)

## 3.1 What is MCP?
**What.** An open protocol that lets an AI application discover and use external **capabilities** from any compliant
**server** in one standard way. Messages are JSON-RPC 2.0. You write a tool once as an MCP server and every MCP-aware
client (agent frameworks, IDEs, chat apps) can use it.

**Why.** Before MCP, each framework needed its own adapter for each tool: N frameworks x M tools = N x M integrations.
With MCP it is N + M.

**Real-time use case.** The bank exposes `calculate_emi`, `lookup_policy` and `check_balance` once as an MCP server.
A LangGraph agent, a MAF agent and an IDE assistant all use the same server with no new integration code.

## 3.2 The building blocks
| Concept | Side | Meaning | Example |
|---|---|---|---|
| **Tool** | Server feature | A function the *model* may call (can have side effects) | `calculate_emi` |
| **Resource** | Server feature | Data the *application* loads as context (read-only, addressed by URI) | `policy://rtgs` |
| **Prompt** | Server feature | A reusable template the *user* picks | `loan_review` |
| **Sampling** | Client feature | Server asks the client's model to generate text | summarise a file |
| **Elicitation** | Client feature | Server asks the user for more input | "which account?" |
| **Roots** | Client feature | Which folders/URIs the server may touch | project directory |

Control model to remember: **tools = model-controlled, resources = app-controlled, prompts = user-controlled.**

## 3.3 Transports
| Transport | Use | Notes |
|---|---|---|
| **stdio** | Local tool launched by the client as a subprocess | Simple, no network, one client. Never write logs to stdout - it is the protocol channel |
| **Streamable HTTP** | Remote/shared server | Needs authentication, TLS, origin checks |
| In-memory | Unit tests | Client gets the server object directly (Python SDK) |

## 3.4 The 2026 spec change you must know (spec version `2026-07-28`)
The newest spec makes MCP **stateless per request**: the `initialize`/`initialized` handshake and the `Mcp-Session-Id`
header were retired; each request carries the protocol version and client capabilities in `_meta`. Other changes:
`server/discover` for capability discovery, `subscriptions/listen` replacing the old GET stream and
resource subscribe/unsubscribe, cache hints (`ttlMs`, `cacheScope`) on list/read results, and OpenTelemetry trace
context in `_meta`. The previous dated spec is `2025-11-25`. In our run the Python client negotiated `2026-07-28`.
*Why it matters:* servers scale horizontally behind a load balancer without sticky sessions - but tutorials that
describe the handshake describe the old version.

## 3.5 Build a server (Python SDK `mcp` 2.x) - executed code
> **Breaking change:** `from mcp.server.fastmcp import FastMCP` no longer exists in 2.x. Use `MCPServer`.

```python
from mcp.server.mcpserver import MCPServer
import bank_tools as bt

server = MCPServer("bank-tools", instructions="Read-only banking helpers.")

@server.tool()
def calculate_emi(principal: float, annual_rate_pct: float, months: int) -> float:
    """Reducing-balance EMI for a loan."""          # the docstring becomes the tool description the model reads
    return bt.calculate_emi(principal, annual_rate_pct, months)

@server.resource("policy://{topic}")
def policy_resource(topic: str) -> str:
    return bt.lookup_policy(topic)

@server.prompt()
def loan_review(principal: float, months: int) -> str:
    return f"Review a loan of {principal:,.0f} over {months} months. Use calculate_emi first."

if __name__ == "__main__":
    server.run("stdio")          # or: uvicorn.run(server.streamable_http_app(), port=8765)
```
The JSON Schema for each tool's inputs is generated from the **type hints** - so accurate hints and a clear docstring are
part of your tool's "prompt".

## 3.6 Use it from a client - executed code
```python
from mcp.client import Client
from mcp import StdioServerParameters

async with Client(server) as c:                                  # 1) in-memory (tests)
    ...
async with Client(StdioServerParameters(command="python", args=["mcp_bank_server.py"])) as c:   # 2) stdio
    ...
async with Client("http://127.0.0.1:8765/mcp") as c:             # 3) streamable HTTP
    tools = await c.list_tools()                                 # tools.tools[i].name / .input_schema
    r = await c.call_tool("calculate_emi", {"principal": 500000, "annual_rate_pct": 12, "months": 24})
    print(r.structured_content, r.is_error)                      # {'result': 23536.74} False
    res = await c.read_resource("policy://rtgs")                 # res.contents[0].text
    p = await c.get_prompt("loan_review", {"principal": "500000", "months": "24"})
```
**Observed output (all three transports identical):**
```
[http] protocol=2026-07-28 tools=['calculate_emi', 'lookup_policy', 'check_balance']
[http] emi -> {'result': 23536.74} is_error=False
[http] unknown account -> is_error=True text='Error executing tool check_balance'
```

### Error semantics - important
A tool that raises does **not** crash the client; the result has `is_error=True`. The SDK hides the exception text
(`'Error executing tool check_balance'`) and logs the traceback on the server. Agents must check `is_error` and either
retry with different arguments or stop. If you want the model to see a useful message, return a clear string or raise a
purpose-made tool error - never leak stack traces or secrets.

## 3.7 Security - the part people skip
| Risk | What happens | Control |
|---|---|---|
| **Tool poisoning / prompt injection** | A malicious server (or data it returns) tells the model to do something harmful | Trust only vetted servers; treat tool output as *data*, never instructions |
| **Over-privileged tools** | `delete_file` available when only reading was needed | Expose the minimum; split read-only and write servers |
| **No approval on side effects** | Agent transfers money unprompted | Human approval on write tools (MAF `approval_mode`, Foundry `require_approval`) |
| **Token leakage / confused deputy** | Server reuses the user's token for other things | Per-user OAuth, scoped tokens, audit logs |
| **Unauthenticated HTTP server** | Anyone on the network calls tools | TLS + auth; bind to localhost for dev; validate Origin |
| **Supply chain** | Installing an unknown server runs its code | Pin versions, review, sandbox |

Our demo server is deliberately **read-only**: `transfer_funds` from Day 24 is *not* exposed.

## 3.8 Common mistakes
1. Using `FastMCP` import on `mcp>=2` (fails) - or the reverse, `MCPServer` on `mcp<2`.
2. Printing debug text to stdout in a stdio server (corrupts the protocol stream) - log to stderr.
3. Vague tool descriptions - the model picks the wrong tool.
4. Exposing 60 tools to one agent. Tool choice quality drops; group tools by purpose or use a tool filter.
5. Ignoring `is_error`.
6. Treating a tool's returned text as trustworthy instructions.

## 3.9 Quick check
1. Which MCP feature is model-controlled, which app-controlled, which user-controlled? (Tool / resource / prompt.)
2. When is stdio right and when HTTP? (Local single-user vs remote/shared.)
3. What replaced `FastMCP` in `mcp` 2.x? (`mcp.server.mcpserver.MCPServer`.)
4. Why can the newest spec scale without sticky sessions? (No handshake/session id; each request self-contained.)
