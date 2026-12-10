# 05 - Microsoft Foundry Agent Service ("Agent as a Service")

> **Status of examples:** the code below was **not run against a live Azure project** (no subscription available here).
> Syntax was checked against `azure-ai-projects 2.11.0`; the HTTP requests it produces were captured offline
> (`code/foundry_agent_service.py`). Product names and preview features change quickly - confirm in the current docs.

## 5.1 What is it?
**What.** A managed Azure service (part of **Microsoft Foundry**, formerly Azure AI Foundry) that **hosts and runs agents
for you**: it stores the agent definition, runs the model and tool loop, keeps conversation state, authenticates tools,
scales, and gives you tracing and evaluation. "Agent as a Service" = you consume agents through an API endpoint instead
of running the agent loop in your own servers.

**Why.**
- No agent-loop plumbing, state store or scaling to build.
- Enterprise controls: Microsoft Entra identity, RBAC, networking, content safety, logging.
- Built-in tools (web search, file search, code interpreter, memory) and easy connection to MCP servers and other agents.

**Real-time use case.** The bank's HR-help agent: defined once in Foundry, called from a Teams bot and an intranet page
through the same endpoint; security team gets traces, and admins can roll back to a previous agent version.

## 5.2 Agent types (from Microsoft's overview)
| Type | You provide | Use when |
|---|---|---|
| **Prompt agent** | Model + instructions + tools (no code) | Most Q&A/assistant cases; fastest to ship |
| **Voice-based prompt agent** | Same, for real-time voice | Phone/voice assistants |
| **Hosted agent** | **Your code** (Agent Framework, LangGraph, OpenAI Agents SDK, Anthropic Agent SDK or custom) packaged as a container or .zip; Foundry gives it a managed endpoint, scaling, a dedicated Entra identity and session state | Custom logic or multi-agent workflows you wrote yourself |
| **Ephemeral agent** | Call the Responses API directly with nothing persisted | One-off or stateless calls |

**Where MAF fits:** write a multi-agent MAF workflow (Guide 04), package it as a **hosted agent**, and Foundry runs it as a
service. Or use `FoundryChatClient` to just use a Foundry-deployed model from MAF code that runs elsewhere.

## 5.3 Vocabulary (current)
| Concept | Meaning |
|---|---|
| **Agent** | Named, **versioned** definition. Each `create_version` with a changed definition makes a new version |
| **Conversation** | Server-side durable state for one chat (replaces the classic "thread") |
| **Response** | One model/agent turn produced by `responses.create` (replaces the classic "run") |
| **Item** | A message or tool call/output inside a conversation |
| **Tool** | Capability the agent can use (built-in, function, OpenAPI, MCP, A2A) |
| **Toolbox** | A managed bundle of tools exposed as one MCP-compatible endpoint |

A third-party training site summarises the rename as *threads -> conversations, runs -> responses, messages -> items,
connected agents -> A2A tool*, and says classic agents retire on 31 March 2027. **Treat the retirement date as
unverified** - it was not in the Microsoft pages we read. Verify before migrating production workloads.

## 5.4 Create a prompt agent and chat (syntax verified, NOT run live)
```bash
pip install azure-ai-projects azure-identity
az login
```
```python
import os
from azure.identity import DefaultAzureCredential
from azure.ai.projects import AIProjectClient
from azure.ai.projects.models import PromptAgentDefinition

project = AIProjectClient(endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],     # https://<res>.services.ai.azure.com/api/projects/<proj>
                          credential=DefaultAzureCredential())

agent = project.agents.create_version(
    agent_name="bank-helper",
    definition=PromptAgentDefinition(model=os.environ["FOUNDRY_MODEL"],           # your deployment name
                                     instructions="You answer bank policy questions briefly."))

openai = project.get_openai_client()                       # OpenAI-compatible client bound to the project
conversation = openai.conversations.create()               # state lives on the server
ref = {"agent_reference": {"name": agent.name, "type": "agent_reference"}}

r1 = openai.responses.create(conversation=conversation.id, input="What is the RTGS minimum?", extra_body=ref)
print(r1.output_text)
r2 = openai.responses.create(conversation=conversation.id, input="And IMPS?", extra_body=ref)   # remembers r1
```
**What the SDK sends (captured offline, real output of our test):**
```
POST .../api/projects/proj/agents/router/versions?api-version=v1
{"definition": {"model": "gpt-4.1", "instructions": "You are a router.", "tools": [...], "kind": "prompt"}}

POST .../api/projects/proj/openai/v1/conversations            {}
POST .../api/projects/proj/openai/v1/responses
{"conversation": "conv_1", "input": "hi", "agent_reference": {"name": "router", "type": "agent_reference"}}
```
Note that `extra_body` fields are merged into the top level of the request. Other methods on `project.agents` (listed from
the installed SDK): `get`, `list`, `list_versions`, `get_version`, `delete_version`, `delete`, `enable`, `disable`,
`create_session`, `list_sessions`, `create_version_from_code`, `create_version_from_manifest`, optimisation-job
methods and Microsoft 365 publish methods.

## 5.5 Tools: connect MCP and other agents
```python
from azure.ai.projects.models import A2ATool, MCPTool, PromptAgentDefinition

definition = PromptAgentDefinition(
    model=os.environ["FOUNDRY_MODEL"],
    instructions="Use the bank MCP tools for numbers. Ask the risk agent for risk opinions.",
    tools=[
        MCPTool(server_label="bank", server_url="https://mcp.example.com/mcp", require_approval="always"),
        A2ATool(base_url="https://agents.example.com/risk", a2a_version="1.0"),   # reads the remote Agent Card
    ])
```
- `require_approval="always"` makes the service pause for approval before each MCP tool call (sensible for tools with side effects).
- The service-hosted MCP tool needs a **reachable HTTPS server URL** - our stdio demo server is for local MAF use, not for this.
- Built-in tools (web search, file search, code interpreter, memory), function tools, OpenAPI tools and Azure Functions-hosted MCP servers are also supported per the docs. Auth options include key, Entra identity and OAuth on-behalf-of.

## 5.6 Multi-agent on Foundry - which route?
| Route | How | When |
|---|---|---|
| Prompt agent + **A2A tool** | One agent delegates to another agent over A2A | Agents owned by different teams |
| Prompt agent + **MCP tools** | Specialist logic lives in tool servers | Mostly deterministic specialists |
| **Hosted agent running a MAF workflow** | Your orchestration code, managed runtime | Full control over coordination (Guide 01/04) |
Foundry's overview page documents no separate "multi-agent API"; coordination is done through these building blocks.

## 5.7 MAF using Foundry (syntax verified, NOT run live)
```python
from agent_framework import Agent
from agent_framework_foundry import FoundryChatClient
client = FoundryChatClient(project_endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
                           model=os.environ["FOUNDRY_MODEL"], credential=DefaultAzureCredential())
agent = Agent(client, "You are a concise banking assistant.", name="bank")
```
The `agent_framework_foundry` package also exports `FoundryAgent` (wraps an *existing* Foundry agent by name/version),
`FoundryMemoryProvider` and evaluation helpers.

## 5.8 Operating it
- **Versioning:** keep instructions in source control; every changed definition is a new version - treat as a release.
- **Identity:** use Entra identities and least-privilege roles, not shared keys; hosted agents get a dedicated identity.
- **Observability:** use the service's tracing and evaluation; log tool calls and approvals.
- **Cost:** model tokens + tool usage + hosted compute. Set budgets and alerts; a looping multi-agent design multiplies cost.
- **Safety:** content filters, approval on write tools, red-team prompt injection through tool outputs.

## 5.9 Common mistakes
1. Using old "threads and runs" tutorials; use conversations and responses.
2. Forgetting `agent_reference` in `extra_body`, so the call goes to a bare model.
3. Pointing `MCPTool` at a localhost/stdio server.
4. Granting broad roles instead of least privilege.
5. Editing an agent in the portal and not recording the change in source control.

## 5.10 Quick check
1. Prompt agent vs hosted agent? (No code vs your code in a managed container.)
2. What replaces threads and runs? (Conversations and responses.)
3. How do you attach a conversation to an agent in `responses.create`? (`extra_body={"agent_reference": {...}}`.)
4. Where do you run your own MAF multi-agent workflow on Foundry? (As a hosted agent.)
