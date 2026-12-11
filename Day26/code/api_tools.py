"""Day 26 - Calling an external HTTP API safely from an agent tool.
Rules shown here: base URL + auth header set ONCE (never by the model), explicit timeout, map HTTP status ->
Transient vs Permanent errors (so the orchestrator knows whether to retry), return a SMALL trimmed result."""
from __future__ import annotations
import httpx
from tool_orchestration import PermanentError, TransientError


class BankApiTool:
    def __init__(self, client: httpx.Client):
        """`client` is any httpx.Client. Production: httpx.Client(base_url="https://api.bank.example", timeout=5.0,
        headers={"X-API-Key": os.environ["BANK_API_KEY"]}). Tests: FastAPI's TestClient (an httpx.Client subclass)."""
        self.client = client

    def _get(self, path: str, **params) -> dict:
        try:
            resp = self.client.get(path, params=params or None)
        except (httpx.TimeoutException, httpx.TransportError) as e:
            raise TransientError(f"network problem: {type(e).__name__}") from e
        if resp.status_code in (429, 500, 502, 503, 504):
            raise TransientError(f"HTTP {resp.status_code}")                 # retry later
        if resp.status_code in (400, 401, 403, 404, 422):
            raise PermanentError(f"HTTP {resp.status_code}: {resp.json().get('detail', '')}")   # retrying will not help
        resp.raise_for_status()
        return resp.json()

    def account_balance(self, account_id: str) -> dict:
        d = self._get(f"/v1/accounts/{account_id}/balance")
        return {"account_id": d["account_id"], "balance": d["balance"]}      # trim: do not hand the model the raw payload

    def product_rate(self, product: str) -> dict:
        return self._get(f"/v1/rates/{product}")

    def flaky(self, key: str, fail_first: int = 2) -> dict:
        return self._get("/v1/flaky", key=key, fail_first=fail_first)
