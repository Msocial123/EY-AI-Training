"""Day 26 - A MOCK external 'core banking' REST API (FastAPI). Stands in for any third-party API the agent must call.
It deliberately misbehaves on request so retries, 4xx handling and auth can be demonstrated:
    GET /v1/flaky?fail_first=2   -> HTTP 503 for the first 2 calls, then 200
Real systems: same ideas, different vendor."""
from __future__ import annotations
from fastapi import Depends, FastAPI, Header, HTTPException

API_KEY = "demo-key-123"        # training value only; real keys come from a secret manager, never source code
BALANCES = {"ACC-1001": 150000.0, "ACC-2002": 20000.0}
RATES = {"home": 8.5, "personal": 12.0}


def create_core_app() -> FastAPI:
    app = FastAPI(title="Mock Core Banking")
    app.state.flaky_calls = {}

    def auth(x_api_key: str = Header(default="")):
        if x_api_key != API_KEY:
            raise HTTPException(status_code=401, detail="bad api key")

    @app.get("/v1/accounts/{account_id}/balance", dependencies=[Depends(auth)])
    def balance(account_id: str):
        if account_id not in BALANCES:
            raise HTTPException(status_code=404, detail="account not found")
        return {"account_id": account_id, "balance": BALANCES[account_id], "currency": "INR"}

    @app.get("/v1/rates/{product}", dependencies=[Depends(auth)])
    def rate(product: str):
        if product not in RATES:
            raise HTTPException(status_code=404, detail="unknown product")
        return {"product": product, "annual_rate_pct": RATES[product]}

    @app.get("/v1/flaky", dependencies=[Depends(auth)])
    def flaky(key: str = "default", fail_first: int = 2):
        n = app.state.flaky_calls[key] = app.state.flaky_calls.get(key, 0) + 1
        if n <= fail_first:
            raise HTTPException(status_code=503, detail="temporarily unavailable")
        return {"ok": True, "calls_needed": n}

    return app


app = create_core_app()      # so you can run:  uvicorn core_banking_api:app --port 9000
