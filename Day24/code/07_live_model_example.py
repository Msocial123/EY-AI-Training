"""
Day 24 - Demo 7 (LIVE - NOT RUN in the course build): the same agent with a real chat model.
Needs a provider package and API key, e.g.   pip install langchain-anthropic   &&   export ANTHROPIC_API_KEY=...
Set MODEL to "<provider>:<model-name>" (check your provider's current model names; the value below is only an example).

    MODEL="anthropic:claude-sonnet-5-5" python 07_live_model_example.py

Only the model object changes versus the offline demos - tools, middleware, checkpointer and graph code are identical.
Compile-checked and import-checked offline (init_chat_model and create_agent signatures confirmed); never invoked.
"""
import os

from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware, ModelCallLimitMiddleware, ToolCallLimitMiddleware
from langchain.chat_models import init_chat_model
from langchain.tools import tool
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

import bank_tools as bt


@tool
def lookup_policy(topic: str) -> str:
    """Find bank policy text by a topic keyword such as rtgs, imps, foreclosure, dormant or card."""
    return bt.lookup_policy(topic)


@tool
def calculate_emi(principal: float, annual_rate_pct: float, months: int) -> float:
    """Monthly EMI for a loan: principal in rupees, annual interest rate in percent, tenure in months."""
    return bt.calculate_emi(principal, annual_rate_pct, months)


@tool
def transfer_funds(from_account: str, to_account: str, amount: float) -> str:
    """Move money between accounts. Requires human approval."""
    return bt.transfer_funds(from_account, to_account, amount)


if __name__ == "__main__":
    model = init_chat_model(os.environ["MODEL"], temperature=0)      # temperature support varies by model - remove if your model rejects it
    agent = create_agent(
        model, [lookup_policy, calculate_emi, transfer_funds],
        system_prompt=("You are a careful bank assistant. Use tools for facts and arithmetic; never compute EMI yourself. "
                       "If the policy tool returns NOT_FOUND, say you do not know."),
        middleware=[ModelCallLimitMiddleware(run_limit=8, exit_behavior="end"),       # cost / runaway guards
                    ToolCallLimitMiddleware(run_limit=6, exit_behavior="end"),
                    HumanInTheLoopMiddleware(interrupt_on={"transfer_funds": True})],
        checkpointer=InMemorySaver(),
    )
    cfg = {"configurable": {"thread_id": "demo"}}
    result = agent.invoke({"messages": [HumanMessage("EMI for 5,00,000 at 12% for 24 months, and is foreclosing a floating loan penalised?")]}, cfg)
    print(result["messages"][-1].content)
