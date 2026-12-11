"""Day 26 - Agent chaining: output of agent N becomes input of agent N+1.
Two ideas that make chains safe:
  1. TYPED CONTRACTS between links (pydantic). If an agent returns junk, the chain stops at that link - not three links later.
  2. SAGA / compensation. A chain with side effects needs an 'undo' for each completed step if a later step fails.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Callable
from pydantic import BaseModel, Field, ValidationError


class LoanRequest(BaseModel):
    customer_id: str
    principal: float = Field(gt=0, le=10_000_000)
    months: int = Field(gt=0, le=360)


class Assessment(BaseModel):
    customer_id: str
    principal: float
    months: int
    risk: str = Field(pattern="^(low|medium|high)$")
    emi: float


class Offer(BaseModel):
    customer_id: str
    emi: float
    approved: bool
    reason: str


class ChainError(Exception):
    def __init__(self, link: str, message: str):
        super().__init__(f"[{link}] {message}")
        self.link = link


@dataclass
class Link:
    name: str
    run: Callable[[BaseModel], dict]          # an agent (or plain function) returning a dict
    out_model: type[BaseModel]


def run_chain(links: list[Link], first_input: BaseModel) -> list[BaseModel]:
    current, outputs = first_input, []
    for link in links:
        raw = link.run(current)
        try:
            current = link.out_model.model_validate(raw)                 # contract check at EVERY hop
        except ValidationError as e:
            raise ChainError(link.name, f"output broke the contract: {e.errors()[0]['loc']} {e.errors()[0]['type']}") from e
        outputs.append(current)
    return outputs


@dataclass
class Saga:
    """Run steps in order; if one fails, run the compensations of the completed steps in REVERSE order."""
    steps: list[tuple[str, Callable[[], object], Callable[[], object]]] = field(default_factory=list)   # (name, do, undo)
    log: list[str] = field(default_factory=list)

    def add(self, name: str, do: Callable, undo: Callable) -> "Saga":
        self.steps.append((name, do, undo)); return self

    def run(self) -> bool:
        done: list[tuple[str, Callable]] = []
        for name, do, undo in self.steps:
            try:
                do(); self.log.append(f"do:{name}"); done.append((name, undo))
            except Exception as e:
                self.log.append(f"FAILED:{name}:{e}")
                for n, u in reversed(done):
                    u(); self.log.append(f"undo:{n}")
                return False
        return True
