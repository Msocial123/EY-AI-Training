"""Day 25 - Microsoft Foundry Agent Service ("agent as a service") with the azure-ai-projects 2.x SDK.

TWO PARTS
  A) `live_*` functions: real code. They need an Azure subscription, a Foundry project and a model deployment.
     NOT RUN in this course build (no Azure access) - syntax was checked against the installed SDK and docs.
  B) `offline_*` functions: build the same requests against a MOCK transport and show the exact HTTP the SDK would
     send. This verifies our syntax and payload shape; it does not prove a live service accepts them.

Setup for live use:
    az login
    export FOUNDRY_PROJECT_ENDPOINT="https://<resource>.services.ai.azure.com/api/projects/<project>"
    export FOUNDRY_MODEL="<your model deployment name>"
"""
from __future__ import annotations
import json, os


# ------------------------------------------------------------------ A) LIVE (needs Azure) ------------------
def live_prompt_agent_chat():
    from azure.identity import DefaultAzureCredential
    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import PromptAgentDefinition

    project = AIProjectClient(endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"], credential=DefaultAzureCredential())
    agent = project.agents.create_version(                      # each changed definition = a NEW VERSION
        agent_name="bank-helper",
        definition=PromptAgentDefinition(model=os.environ["FOUNDRY_MODEL"],
                                         instructions="You answer bank policy questions briefly."),
    )
    openai = project.get_openai_client()                        # an OpenAI-compatible client bound to the project
    conversation = openai.conversations.create()                # server-side state (replaces classic "threads")
    ref = {"agent_reference": {"name": agent.name, "type": "agent_reference"}}
    r1 = openai.responses.create(conversation=conversation.id, input="What is the RTGS minimum?", extra_body=ref)
    print(r1.output_text)
    r2 = openai.responses.create(conversation=conversation.id, input="And IMPS?", extra_body=ref)  # remembers context
    print(r2.output_text)


def live_agent_with_mcp_and_a2a():
    """A prompt agent that can call a remote MCP server and a remote A2A agent."""
    from azure.identity import DefaultAzureCredential
    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import A2ATool, MCPTool, PromptAgentDefinition
    project = AIProjectClient(endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"], credential=DefaultAzureCredential())
    return project.agents.create_version(
        agent_name="router",
        definition=PromptAgentDefinition(
            model=os.environ["FOUNDRY_MODEL"],
            instructions="Use the bank MCP tools for numbers. Ask the risk agent for risk opinions.",
            tools=[MCPTool(server_label="bank", server_url="https://mcp.example.com/mcp", require_approval="always"),
                   A2ATool(base_url="https://agents.example.com/risk", a2a_version="1.0")]),
    )


def live_maf_on_foundry():
    """Microsoft Agent Framework using a Foundry-hosted model (package: agent-framework-foundry)."""
    import asyncio
    from azure.identity import DefaultAzureCredential
    from agent_framework import Agent
    from agent_framework_foundry import FoundryChatClient

    async def main():
        client = FoundryChatClient(project_endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"],
                                   model=os.environ["FOUNDRY_MODEL"], credential=DefaultAzureCredential())
        agent = Agent(client, "You are a concise banking assistant.", name="bank")
        print((await agent.run("RTGS minimum?")).text)
    asyncio.run(main())


# ------------------------------------------------------------------ B) OFFLINE (mock transport) -----------
class _Cred:
    def get_token(self, *a, **k):
        from azure.core.credentials import AccessToken
        return AccessToken("fake-token", 9_999_999_999)
    def close(self): pass


def offline_create_version_payload() -> dict:
    """Capture the HTTP request create_version would send. No network involved."""
    from azure.core.pipeline.transport import RequestsTransport
    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import A2ATool, MCPTool, PromptAgentDefinition
    captured = {}

    class Capture(RequestsTransport):
        def send(self, request, **kw):
            captured.update(method=request.method, url=request.url, body=json.loads(request.body))
            raise RuntimeError("captured")

    project = AIProjectClient("https://acct.services.ai.azure.com/api/projects/proj", _Cred(), transport=Capture())
    definition = PromptAgentDefinition(
        model="gpt-4.1", instructions="You are a router.",
        tools=[MCPTool(server_label="bank", server_url="https://mcp.example.com/mcp", require_approval="always"),
               A2ATool(base_url="https://agents.example.com/risk", a2a_version="1.0")])
    try:
        project.agents.create_version(agent_name="router", definition=definition)
    except RuntimeError:
        pass
    return captured


def offline_conversation_and_response_payload() -> list[tuple[str, str, str]]:
    """Capture the two calls behind a chat turn: create a conversation, then a response that references the agent."""
    import httpx2 as httpx                                      # the OpenAI client in this SDK build uses httpx2
    from azure.ai.projects import AIProjectClient
    seen: list[tuple[str, str, str]] = []

    def handler(req):
        seen.append((req.method, str(req.url), req.content.decode() if req.content else ""))
        if req.url.path.endswith("/conversations"):
            return httpx.Response(200, json={"id": "conv_1", "object": "conversation", "created_at": 1, "metadata": {}})
        return httpx.Response(500, json={"error": {"message": "stop"}})

    project = AIProjectClient("https://acct.services.ai.azure.com/api/projects/proj", _Cred())
    oc = project.get_openai_client(http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    conv = oc.conversations.create()
    try:
        oc.with_options(max_retries=0).responses.create(
            conversation=conv.id, input="hi", extra_body={"agent_reference": {"name": "router", "type": "agent_reference"}})
    except Exception:
        pass
    return seen


if __name__ == "__main__":
    p = offline_create_version_payload()
    print(p["method"], p["url"]); print(json.dumps(p["body"], indent=1))
    for m, u, b in offline_conversation_and_response_payload():
        print(m, u, b)
