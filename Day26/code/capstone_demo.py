"""Day 26 capstone - run the whole stack in one process:
real Redis (if available) + FastAPI agent service + mock core-banking API + SQLite + event queue + worker."""
from __future__ import annotations
import json, os, tempfile
from fastapi.testclient import TestClient
from bank_db import init_db
from core_banking_api import API_KEY, create_core_app
from agent_service import SERVICE_KEY, create_app, make_worker_handler
from redis_client import get_redis


def main():
    r, kind = get_redis()
    r.flushdb() if "real" in kind and os.environ.get("DEMO_FLUSH") == "1" else None
    print("Redis:", kind)
    db = os.path.join(tempfile.mkdtemp(), "bank.db"); init_db(db)
    core = TestClient(create_core_app(), base_url="http://core-bank", headers={"X-API-Key": API_KEY})
    app = create_app(r, db, core)
    c, H = TestClient(app), {"X-API-Key": SERVICE_KEY}

    def chat(m, user="u1", sess="s1"):
        return c.post("/chat", headers=H, json={"session_id": sess, "user_id": user, "message": m}).json()

    print("1. DB tool       :", chat("Show loans for C1")["steps"][0]["tool"])
    print("2. API tool      :", chat("balance of ACC-1001")["answer"])
    print("3. long memory   :", c.post("/memory/facts", headers=H, json={"user_id": "u1", "key": "language", "value": "Hindi"}).json())
    print("4. forget (GDPR) :", c.delete("/memory/u1", headers=H).json())
    job = c.post("/jobs", headers=H, json={"customer_id": "C1"}).json()
    print("5. async job     :", job, "->", c.get(f"/jobs/{job['job_id']}", headers=H).json()["status"])
    stats = app.state.queue.consume_once(make_worker_handler(r, db), consumer="worker-1")
    done = c.get(f"/jobs/{job['job_id']}", headers=H).json()
    print("6. worker ran    :", stats, "->", done["status"], done["result"])


if __name__ == "__main__":
    main()
