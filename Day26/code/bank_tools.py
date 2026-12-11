"""Day 24 - the shared toy world every demo uses: a fictional bank, a tiny policy knowledge base and four tools.
Plain Python functions (no framework) so the same logic is reused from-scratch, in LangChain and in LangGraph."""
from __future__ import annotations

POLICIES = {   # fictional, training only
    "rtgs": "RTGS minimum amount is 2,00,000 rupees. There is no maximum limit for RTGS.",
    "imps": "IMPS limit is 5,00,000 rupees per transaction through net banking and works on holidays.",
    "foreclosure": "Floating rate loans have no prepayment penalty. Fixed rate loans carry a foreclosure charge of 4 percent of outstanding principal before 12 EMIs and 2 percent after.",
    "dormant": "An account becomes dormant after 24 months without customer-initiated transactions. Reactivation needs a written request with current KYC documents.",
    "card": "Report a lost card within 3 working days for zero liability. A replacement card is dispatched within 5 working days.",
}

ACCOUNTS = {"ACC-1001": 150_000.0, "ACC-2002": 20_000.0}


def lookup_policy(topic: str) -> str:
    """Return the policy text whose keyword appears in the topic, else NOT_FOUND."""
    t = topic.lower()
    for key, text in POLICIES.items():
        if key in t:
            return text
    return "NOT_FOUND"


def calculate_emi(principal: float, annual_rate_pct: float, months: int) -> float:
    """Reducing-balance EMI: P*r*(1+r)^n / ((1+r)^n - 1), r = annual_rate/12/100. Rounded to 2 decimals."""
    if months <= 0 or principal <= 0:
        raise ValueError("principal and months must be positive")
    r = annual_rate_pct / 12 / 100
    if r == 0:
        return round(principal / months, 2)
    f = (1 + r) ** months
    return round(principal * r * f / (f - 1), 2)


def check_balance(account_id: str) -> float:
    if account_id not in ACCOUNTS:
        raise KeyError(f"unknown account {account_id}")
    return ACCOUNTS[account_id]


def transfer_funds(from_account: str, to_account: str, amount: float) -> str:
    """SIDE EFFECT: moves money in the in-memory ledger. Agents must gate this behind approval."""
    if amount <= 0:
        raise ValueError("amount must be positive")
    if ACCOUNTS.get(from_account, 0) < amount:
        raise ValueError("insufficient funds")
    ACCOUNTS[from_account] -= amount
    ACCOUNTS[to_account] = ACCOUNTS.get(to_account, 0) + amount
    return f"transferred {amount:,.0f} from {from_account} to {to_account}"


def reset_ledger() -> None:
    ACCOUNTS.clear(); ACCOUNTS.update({"ACC-1001": 150_000.0, "ACC-2002": 20_000.0})
