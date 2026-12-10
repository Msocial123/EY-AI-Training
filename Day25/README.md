# Day 25 - Multi-Agent Coordination Patterns, MCP, Microsoft Agent Framework and Foundry Agent Service

**Topics (as given):** Multi-agent coordination patterns (MCP) · Frameworks: AI Foundry - Agent as a Service, Microsoft Agent Framework (MAF)

> **How "(MCP)" was interpreted.** In the topic list "MCP" follows "multi-agent coordination patterns", but in today's
> agent world MCP almost always means the **Model Context Protocol**. This pack covers **both**: coordination patterns
> (Guides 01-02) and the Model Context Protocol (Guide 03), because the two meet in every real system. If your
> syllabus meant only one of them, simply skip the other guide.

## Why this day matters
Day 24 built ONE agent (lifecycle + planning loop). Day 25 asks: what happens when one agent is not enough? You split
work across several agents, connect them to tools through a standard protocol (MCP), build them with a framework
(MAF) and run them as a managed service (Foundry Agent Service).

## Files
| File | What you learn |
|---|---|
| `01_Multi_Agent_Coordination_Patterns.md` | Supervisor, handoff, pipeline, fan-out/fan-in, group chat, blackboard, agent-as-tool; when NOT to use multi-agent |
| `02_Agent_Communication_and_State.md` | How agents talk: messages, shared state, A2A vs MCP, loop and cost guards |
| `03_Model_Context_Protocol.md` | MCP: tools/resources/prompts, transports, server + client code, security, the 2026 spec changes |
| `04_Microsoft_Agent_Framework.md` | MAF: Agent, tools, MCP tools, Workflows, 5 orchestrations, checkpoints |
| `05_Foundry_Agent_Service.md` | Foundry Agent Service: agent types, create_version, conversations, responses, tools, hosted agents |
| `06_Choosing_Testing_and_Production.md` | Decision guide, testing, observability, security, cost |
| `07_Labs_Quiz_Cheatsheet.md` | 5 labs, 15-question quiz with answers, one-page cheatsheet |
| `code/` | 8 runnable files + 19 offline tests |

## HONEST LABELLING - what was actually executed
| Item | Status |
|---|---|
| From-scratch patterns (`multi_agent_patterns.py`) | **Executed**, tested (scripted agents, no LLM) |
| MCP server + client over in-memory, stdio and streamable HTTP | **Executed** on `mcp 2.3.0` (protocol negotiated: `2026-07-28`) |
| MAF Agent + Python tool + MCP tool | **Executed** with a scripted model client (real MAF tool loop, scripted model decisions) |
| MAF Sequential, Concurrent, Group chat, Handoff, Workflow graph, checkpoint resume | **Executed** with scripted agents |
| MAF Magentic orchestration | **NOT executed** (needs a real planning LLM). Explained only |
| Foundry Agent Service (create agent, conversation, response) | **NOT run live** (no Azure account here). Syntax verified against the installed SDK; request payloads captured offline through a mock transport |
| Any real LLM answer quality | **Not tested.** Scripted models prove plumbing, not intelligence |

## Version warnings (read before copying code from older tutorials)
1. **Python `mcp` 2.x renamed `FastMCP`.** `from mcp.server.fastmcp import FastMCP` now fails. Use
   `from mcp.server.mcpserver import MCPServer`, or pin `mcp<2` for old code.
2. **MCP spec `2026-07-28`** removed the `initialize` handshake and `Mcp-Session-Id`; every request is self-contained.
   Older blog posts describing sessions and handshakes describe the previous spec (`2025-11-25`).
3. **MAF is 1.0+** (Python and .NET). It replaces Semantic Kernel and AutoGen for new work. Many 2025 tutorials use
   preview-era names; use the signatures in Guide 04, which were checked against `agent-framework 1.27.0`.
4. **Foundry vocabulary changed**: agents are versioned (`create_version`), chats use *conversations* and *responses*
   (not threads and runs). A third-party article states the older "classic" agents retire on 31 March 2027 - that date
   was **not confirmed in the official pages we read**; check Microsoft's current notice before planning a migration.
5. Package names/versions pinned in `code/requirements.txt` (tested 10 Dec 2026).

## Run it
```bash
cd code
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q                      # 19 offline tests
python multi_agent_patterns.py           # coordination patterns
python mcp_client_demo.py                # MCP over 3 transports
python maf_agent_and_mcp.py              # MAF agent + MCP tools
python maf_orchestrations.py             # 4 MAF orchestrations
python maf_workflow_graph.py             # MAF workflow + checkpoint resume
python foundry_agent_service.py          # offline Foundry request payloads
```

## Push to GitHub
```bash
cd EY-AI-Training
cp -r /path/to/Day25 .
git add Day25 && git commit -m "Add Day 25 materials" && git push
```
