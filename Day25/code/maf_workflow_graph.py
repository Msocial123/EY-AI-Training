"""Day 25 - MAF Workflow (graph): Executors + edges + shared output + checkpoints. Developer decides the route."""
from __future__ import annotations
import asyncio
from typing_extensions import Never
from agent_framework import Executor, FileCheckpointStorage, WorkflowBuilder, WorkflowContext, handler
import bank_tools as bt


class ClassifyRequest(Executor):
    """Deterministic step: pick a route from the text. (Could be an LLM; here it is plain code.)"""
    def __init__(self):
        super().__init__(id="classify")

    @handler
    async def run(self, request: str, ctx: WorkflowContext[str]) -> None:
        await ctx.send_message(request)             # send to the next executor(s) along the edges


class LoanStep(Executor):
    def __init__(self):
        super().__init__(id="loan")

    @handler
    async def run(self, request: str, ctx: WorkflowContext[str]) -> None:
        await ctx.send_message(f"EMI={bt.calculate_emi(500000, 12, 24)}")


class PolicyStep(Executor):
    def __init__(self):
        super().__init__(id="policy")

    @handler
    async def run(self, request: str, ctx: WorkflowContext[str]) -> None:
        await ctx.send_message(f"POLICY={bt.lookup_policy(request)[:30]}")


class Collect(Executor):
    """Fan-in: receives a LIST of results (one per upstream branch) and yields the workflow output."""
    def __init__(self):
        super().__init__(id="collect")

    @handler
    async def run(self, parts: list[str], ctx: WorkflowContext[Never, str]) -> None:
        await ctx.yield_output(" | ".join(sorted(parts)))


async def run_graph(checkpoint_dir: str | None = None):
    classify, loan, policy, collect = ClassifyRequest(), LoanStep(), PolicyStep(), Collect()
    storage = FileCheckpointStorage(checkpoint_dir) if checkpoint_dir else None
    wf = (WorkflowBuilder(start_executor=classify, checkpoint_storage=storage)
          .add_fan_out_edges(classify, [loan, policy])      # classify -> loan AND policy in parallel (a "superstep")
          .add_fan_in_edges([loan, policy], collect)        # wait for both, then collect
          .build())
    result = await wf.run("rtgs loan")
    print("workflow outputs ->", result.get_outputs())
    return wf, result


async def resume_from_iteration(checkpoint_dir: str, iteration: int):
    """Crash recovery: continue the SAME workflow from a saved superstep. Resuming from the LAST checkpoint
    has nothing left to run (empty outputs) - pick an earlier one to see work being replayed."""
    wf, _ = await run_graph(checkpoint_dir)               # (in real life a fresh process builds wf and does not run first)
    storage = FileCheckpointStorage(checkpoint_dir)
    cps = await storage.list_checkpoints(workflow_name=wf.name)
    chosen = next(c for c in cps if c.iteration_count == iteration)
    result = await wf.run(checkpoint_id=chosen.checkpoint_id, checkpoint_storage=storage)
    print(f"resumed from iteration {iteration} ->", result.get_outputs())
    return result.get_outputs()


if __name__ == "__main__":
    import os, tempfile
    d = tempfile.mkdtemp()
    asyncio.run(resume_from_iteration(d, 1))
    print("checkpoint files written:", len(os.listdir(d)))
