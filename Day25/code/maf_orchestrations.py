"""Day 25 - MAF built-in orchestrations, run offline with scripted agents.
Sequential, Concurrent (+aggregator), Group chat (+selection_func), Handoff."""
from __future__ import annotations
import asyncio
from agent_framework import Content
from agent_framework.orchestrations import ConcurrentBuilder, GroupChatBuilder, HandoffBuilder, SequentialBuilder
from maf_scripted import call, last_text, last_user_text, make_agent, text


async def sequential():
    researcher = make_agent("researcher", lambda m, t: text(f"FACTS about: {last_user_text(m)}"))
    writer = make_agent("writer", lambda m, t: text(f"DRAFT using [{last_text(m)}]"))
    reviewer = make_agent("reviewer", lambda m, t: text(f"APPROVED: {last_text(m)}"))
    wf = SequentialBuilder(participants=[researcher, writer, reviewer]).build()
    result = await wf.run("RTGS limits")
    out = result.get_outputs()[0]                  # AgentResponse of the LAST participant
    print("sequential ->", out.text)
    return out.text


async def concurrent():
    legal = make_agent("legal", lambda m, t: text("legal: compliant"))
    risk = make_agent("risk", lambda m, t: text("risk: low"))
    cost = make_agent("cost", lambda m, t: text("cost: 2 lakh"))
    wf = ConcurrentBuilder(participants=[legal, risk, cost]).build()
    result = await wf.run("Approve the loan?")
    out = result.get_outputs()[0]
    print("concurrent (default aggregator) ->", out.text)   # simply concatenates the replies, no separator

    async def verdict(results):                    # custom aggregator: list[AgentExecutorResponse] -> anything
        return " | ".join(f"{r.executor_id}={r.agent_response.messages[-1].text}" for r in results)
    wf2 = ConcurrentBuilder(participants=[legal, risk, cost]).with_aggregator(verdict).build()
    out2 = (await wf2.run("Approve the loan?")).get_outputs()[0]
    print("concurrent (custom aggregator) ->", out2)
    return out.text, out2


async def group_chat():
    analyst = make_agent("analyst", lambda m, t: text("analyst: numbers look fine"))
    critic = make_agent("critic", lambda m, t: text("critic: check the RTGS minimum"))

    def round_robin(state):                        # state.current_round, state.participants (name -> description)
        names = list(state.participants)
        return names[state.current_round % len(names)]

    wf = GroupChatBuilder(participants=[analyst, critic], selection_func=round_robin,
                          max_rounds=4, output_from="all").build()     # max_rounds = budget guard
    result = await wf.run("Review the policy")
    turns = [(o.messages[0].author_name, o.text) for o in result.get_outputs()]
    for who, what in turns:
        print("group chat ->", who, "|", what)
    return turns


async def handoff():
    def triage_policy(messages, tools):
        if not any(m.role == "tool" for m in messages):
            h = [t for t in tools if t.startswith("handoff_to_")]   # MAF injects handoff_to_<agent> tools
            return call(h[0]) if h else text("triage: handled")
        return text("triage: handed over")

    triage = make_agent("triage", triage_policy)
    billing = make_agent("billing", lambda m, t: text("billing: invoice corrected"))
    wf = (HandoffBuilder(participants=[triage, billing])
          .with_start_agent(triage)
          .add_handoff(triage, [billing])
          .build())
    result = await wf.run("My invoice is wrong")
    final = [o.text for o in result.get_outputs() if o.text]
    print("handoff ->", final, "| state:", result.get_final_state())
    return final


if __name__ == "__main__":
    for fn in (sequential, concurrent, group_chat, handoff):
        asyncio.run(fn())
