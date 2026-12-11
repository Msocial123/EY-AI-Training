"""Day 26 - Production-style entry point for the agent service.
    uvicorn serve:app --port 8000
Environment: REDIS_URL, DB_PATH (SQLite file), CORE_URL (external bank API base URL), BANK_API_KEY."""
import os
import httpx
from agent_service import create_app
from bank_db import init_db
from redis_client import get_redis

DB_PATH = os.environ.get("DB_PATH", "bank.db")
if not os.path.exists(DB_PATH):
    init_db(DB_PATH)                                   # demo data; a real service connects to an existing database
r, kind = get_redis()
core = httpx.Client(base_url=os.environ.get("CORE_URL", "http://127.0.0.1:9000"), timeout=5.0,
                    headers={"X-API-Key": os.environ.get("BANK_API_KEY", "demo-key-123")})
app = create_app(r, DB_PATH, core)
