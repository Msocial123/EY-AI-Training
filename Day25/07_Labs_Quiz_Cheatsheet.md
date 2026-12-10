# 07 - Labs, Quiz and Cheatsheet

## Labs (all run offline; 20-40 minutes each)
**Lab 1 - Add a pattern.** In `multi_agent_patterns.py` add a `vote(agents, task)` function (majority of answers wins,
tie -> escalate). Write two tests: clear majority, and a tie.

**Lab 2 - Break the loop on purpose.** Build a handoff graph where A -> B -> A and confirm `handoff()` raises after
`max_hops`. Then run MAF's group chat with `max_rounds=2` and observe the orchestrator's final "maximum number of
rounds" message.

**Lab 3 - Your own MCP tool.** Add `@server.tool() def reduce_by_prepayment(principal, annual_rate_pct, months, prepay)`
to `mcp_bank_server.py` returning the new EMI. Call it via `Client(server)` and via stdio. Add a test, including a bad
input that must give `is_error=True`.

**Lab 4 - MAF workflow with a router.** Replace the fan-out in `maf_workflow_graph.py` with
`add_switch_case_edge_group` so "loan" requests go to `LoanStep` and others go to `PolicyStep`. (Check the method
signature with `help(WorkflowBuilder.add_switch_case_edge_group)`.)

**Lab 5 (needs Azure, optional).** Run `live_prompt_agent_chat()` in `foundry_agent_service.py` against a Foundry
project. Print the second answer to confirm conversation memory. Delete the agent version afterwards with
`project.agents.delete_version(agent_name=..., agent_version=...)`.

## Quiz (answers at the end)
1. Which pattern lets a specialist take over the conversation with the user?
2. Which MAF orchestration would you use for "draft -> review -> publish"?
3. What import replaced `mcp.server.fastmcp.FastMCP` in `mcp` 2.x?
4. In MCP, which server feature is controlled by the *model*? By the *application*? By the *user*?
5. Which MCP transport suits a local single-user tool? Which suits a shared remote server?
6. What does `is_error=True` on a tool result tell the client?
7. What did the 2026-07-28 MCP spec remove from the connection setup?
8. A2A or MCP: your agent must call another company's claims-assessment agent.
9. Two guards that stop a group chat from running forever?
10. In Foundry, what replaced "threads" and "runs"?
11. How do you make `responses.create` use your agent?
12. Which Foundry agent type runs *your own* MAF code?
13. Why must workflow executors be idempotent when checkpointing?
14. Why is a scripted-model test insufficient before release?
15. Give two controls against prompt injection arriving through a tool result.

**Answers.** 1 Handoff. 2 `SequentialBuilder`. 3 `mcp.server.mcpserver.MCPServer`. 4 Tools / resources / prompts.
5 stdio / streamable HTTP. 6 The tool failed; check/handle it, don't trust the content. 7 The initialize handshake and
`Mcp-Session-Id` (requests are self-contained). 8 A2A. 9 `max_rounds` and a termination condition / stall limit.
10 Conversations and responses. 11 `extra_body={"agent_reference": {"name": ..., "type": "agent_reference"}}`.
12 Hosted agent. 13 Steps after the checkpoint run again on resume. 14 It proves routing, not model quality; add
real-model evaluation. 15 Treat tool output as data, least-privilege tools, human approval on side effects, output validation.

## One-page cheatsheet
```
PATTERNS   supervisor | handoff | pipeline | fan-out/in | group chat | blackboard | agent-as-tool
GUARDS     max_rounds  max_hops  token budget  timeout  stall limit  approval on writes
MCP        Tool(model) Resource(app) Prompt(user)   stdio | streamable HTTP   spec 2026-07-28 (stateless)
           from mcp.server.mcpserver import MCPServer      # NOT fastmcp.FastMCP (mcp>=2)
           from mcp.client import Client                   # Client(server | StdioServerParameters | "http://.../mcp")
           result.is_error  result.structured_content  c.list_tools().tools
MAF        Agent(client, instructions, name=, tools=[...])      @tool(approval_mode=...)
           MCPStdioTool(name=, command=, args=)  MCPStreamableHTTPTool(name=, url=)
           SequentialBuilder | ConcurrentBuilder(.with_aggregator) | GroupChatBuilder(selection_func, max_rounds,
           output_from="all") | HandoffBuilder(.with_start_agent .add_handoff) | MagenticBuilder
           WorkflowBuilder(start_executor=..., checkpoint_storage=...).add_fan_out_edges/.add_fan_in_edges/.build()
           await wf.run(msg) -> result.get_outputs()
FOUNDRY    project.agents.create_version(agent_name=, definition=PromptAgentDefinition(model=, instructions=, tools=[...]))
           oc = project.get_openai_client(); conv = oc.conversations.create()
           oc.responses.create(conversation=conv.id, input=..., extra_body={"agent_reference": {...}})
           types: prompt | voice | hosted | ephemeral       tools: MCPTool, A2ATool, built-ins
RULE       one agent first; add agents only to fix a named problem
```
