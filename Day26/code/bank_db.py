"""Day 26 - a tiny SQLite bank database plus the SAFE way to let an agent query it.

Three safety layers, each demonstrated in the tests:
  1. Prefer FIXED, parameterised query functions (get_customer_loans) - the model only supplies values.
  2. If free-form SQL is unavoidable, `safe_select` accepts ONE read-only SELECT on allow-listed tables, adds a LIMIT.
  3. Open the connection READ-ONLY (SQLite URI mode=ro) so even a bug cannot write.
"""
from __future__ import annotations
import re
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers(id TEXT PRIMARY KEY, name TEXT NOT NULL, city TEXT);
CREATE TABLE IF NOT EXISTS loans(id TEXT PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES customers(id),
                                 principal REAL NOT NULL, rate_pct REAL NOT NULL, months INTEGER NOT NULL, status TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS transactions(id INTEGER PRIMARY KEY AUTOINCREMENT, customer_id TEXT NOT NULL,
                                        amount REAL NOT NULL, kind TEXT NOT NULL, ts TEXT NOT NULL);
"""
ALLOWED_TABLES = {"customers", "loans", "transactions"}


def init_db(path: str) -> None:
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.execute("DELETE FROM transactions"); con.execute("DELETE FROM loans"); con.execute("DELETE FROM customers")
    con.executemany("INSERT INTO customers VALUES(?,?,?)", [("C1", "Asha Rao", "Bengaluru"), ("C2", "Vikram Shah", "Pune")])
    con.executemany("INSERT INTO loans VALUES(?,?,?,?,?,?)", [("L1", "C1", 500000, 12, 24, "active"),
                                                              ("L2", "C1", 120000, 10, 12, "closed"),
                                                              ("L3", "C2", 800000, 9, 60, "active")])
    con.executemany("INSERT INTO transactions(customer_id,amount,kind,ts) VALUES(?,?,?,?)",
                    [("C1", 23536.74, "emi", "2026-11-05"), ("C1", 50000, "credit", "2026-11-10"),
                     ("C1", 23536.74, "emi", "2026-12-05"), ("C2", 16606.0, "emi", "2026-12-02")])
    con.commit(); con.close()


def connect_readonly(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


# ---- layer 1: fixed, parameterised queries (the model supplies VALUES only) ----
def get_customer_loans(con: sqlite3.Connection, customer_id: str) -> list[dict]:
    rows = con.execute("SELECT id, principal, rate_pct, months, status FROM loans WHERE customer_id = ? ORDER BY id",
                       (customer_id,)).fetchall()                    # "?" placeholder = no SQL injection through values
    return [dict(r) for r in rows]


def recent_transactions(con: sqlite3.Connection, customer_id: str, limit: int = 5) -> list[dict]:
    limit = max(1, min(int(limit), 50))                              # clamp model-supplied numbers
    rows = con.execute("SELECT amount, kind, ts FROM transactions WHERE customer_id = ? ORDER BY ts DESC LIMIT ?",
                       (customer_id, limit)).fetchall()
    return [dict(r) for r in rows]


# ---- layer 2: validated free-form SELECT ----
class UnsafeSQL(ValueError):
    pass


_FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|replace|vacuum)\b|;|--|/\*", re.I)


def safe_select(con: sqlite3.Connection, sql: str, max_rows: int = 20) -> list[dict]:
    s = sql.strip()
    if not s.lower().startswith("select"):
        raise UnsafeSQL("only SELECT statements are allowed")
    if _FORBIDDEN.search(s):
        raise UnsafeSQL("forbidden keyword, comment or statement separator")
    tables = set(re.findall(r"\b(?:from|join)\s+([a-z_][a-z0-9_]*)", s, re.I))
    if not tables or not tables <= ALLOWED_TABLES:
        raise UnsafeSQL(f"tables not allowed: {sorted(tables - ALLOWED_TABLES)}")
    rows = con.execute(f"SELECT * FROM ({s}) LIMIT {int(max_rows)}").fetchall()    # enforce a row cap
    return [dict(r) for r in rows]
