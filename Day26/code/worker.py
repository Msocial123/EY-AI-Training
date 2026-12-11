"""Day 26 - A standalone worker PROCESS: reads events from the Redis stream and runs jobs.
    python worker.py            (start several copies to share the load: set WORKER_NAME differently)
Handles: new events, retry of stuck events (e.g. from a crashed worker), dead-lettering after repeated failures."""
import os
import time
from agent_service import make_worker_handler
from bank_db import init_db
from event_queue import EventQueue
from redis_client import get_redis

DB_PATH = os.environ.get("DB_PATH", "bank.db")
NAME = os.environ.get("WORKER_NAME", f"worker-{os.getpid()}")

if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        init_db(DB_PATH)
    r, kind = get_redis()
    q, handler = EventQueue(r, stream="events:agent"), make_worker_handler(r, DB_PATH)
    print(f"{NAME} using {kind}; waiting for events (Ctrl+C to stop)")
    while True:
        s = q.consume_once(handler, consumer=NAME, count=10)
        q.retry_pending(handler, consumer=NAME, min_idle_ms=30_000)       # take over events idle for 30 s
        if not any(s.values()):
            time.sleep(0.5)
