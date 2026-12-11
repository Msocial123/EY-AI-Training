"""Day 26 - Agent memory in three layers (all executed with real Redis 7 when available).

  SHORT-TERM  : the running conversation. Redis LIST per session, trimmed to a window, with a TTL. Older turns are
                folded into a rolling SUMMARY (here a deterministic stub; in production an LLM call).
  LONG-TERM   : durable facts about the user across sessions. SQLite table (could be Postgres / a vector DB).
                Only STATED facts are stored, PII is redacted first, and the user can ask to forget everything.
  WORKING     : what is assembled into ONE prompt right now (build_context) - the only memory the model actually sees.
"""
from __future__ import annotations
import json
import re
import sqlite3
import time
from typing import Callable

# crude PII patterns for the demo (real systems use a proper PII detector)
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_AADHAAR = re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b")


def redact(text: str) -> str:
    text = _CARD.sub("[CARD]", text)
    text = _AADHAAR.sub("[ID]", text)
    return _PAN.sub("[PAN]", text)


def approx_tokens(text: str) -> int:
    """Rough estimate (about 1 token per 0.75 words). Use the model's real tokenizer in production."""
    return int(len(text.split()) / 0.75) + 1


class ShortTermMemory:
    def __init__(self, r, session_id: str, *, max_messages: int = 6, ttl_seconds: int = 3600,
                 summarizer: Callable[[str, list[dict]], str] | None = None):
        self.r, self.key, self.skey = r, f"mem:short:{session_id}", f"mem:summary:{session_id}"
        self.max_messages, self.ttl = max_messages, ttl_seconds
        self.summarizer = summarizer or default_summarizer

    def add(self, role: str, content: str) -> None:
        self.r.rpush(self.key, json.dumps({"role": role, "content": redact(content), "ts": time.time()}))
        self.r.expire(self.key, self.ttl)                              # idle sessions disappear on their own
        overflow = self.r.llen(self.key) - self.max_messages
        if overflow > 0:                                               # fold the oldest turns into the summary
            old = [json.loads(x) for x in self.r.lrange(self.key, 0, overflow - 1)]
            self.r.set(self.skey, self.summarizer(self.r.get(self.skey) or "", old), ex=self.ttl)
            self.r.ltrim(self.key, overflow, -1)

    def history(self) -> list[dict]:
        return [json.loads(x) for x in self.r.lrange(self.key, 0, -1)]

    def summary(self) -> str:
        return self.r.get(self.skey) or ""

    def clear(self) -> None:
        self.r.delete(self.key, self.skey)


def default_summarizer(previous: str, old_messages: list[dict]) -> str:
    """STUB summariser: keeps the first 12 words of each folded user message. Replace with an LLM call."""
    bits = [" ".join(m["content"].split()[:12]) for m in old_messages if m["role"] == "user"]
    if not bits:
        return previous
    return (previous + " | " if previous else "") + " ; ".join(bits)


class LongTermMemory:
    """Durable per-user facts. Keyword-overlap recall is a STAND-IN for the embedding search you built on Day 19."""
    def __init__(self, path: str = ":memory:"):
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.con.execute("CREATE TABLE IF NOT EXISTS facts(user_id TEXT, key TEXT, value TEXT, source TEXT, ts REAL,"
                         " PRIMARY KEY(user_id, key))")

    def remember(self, user_id: str, key: str, value: str, source: str = "stated") -> bool:
        if source != "stated":                                        # never persist model guesses as facts
            return False
        self.con.execute("INSERT OR REPLACE INTO facts VALUES(?,?,?,?,?)", (user_id, key, redact(value), source, time.time()))
        self.con.commit()
        return True

    def recall(self, user_id: str, query: str, k: int = 3) -> list[tuple[str, str]]:
        words = set(re.findall(r"[a-z]+", query.lower()))
        scored = []
        for key, value in self.con.execute("SELECT key, value FROM facts WHERE user_id=?", (user_id,)):
            overlap = len(words & set(re.findall(r"[a-z]+", f"{key} {value}".lower())))
            if overlap:
                scored.append((overlap, key, value))
        return [(k_, v) for _, k_, v in sorted(scored, reverse=True)[:k]]

    def forget(self, user_id: str) -> int:
        n = self.con.execute("DELETE FROM facts WHERE user_id=?", (user_id,)).rowcount
        self.con.commit()
        return n


def build_context(short: ShortTermMemory, long: LongTermMemory, user_id: str, query: str, token_budget: int = 300) -> str:
    """WORKING memory: pick what fits. Priority: user facts > summary > recent turns (newest first, until budget ends)."""
    parts, used = [], 0
    def take(label: str, text: str) -> bool:
        nonlocal used
        cost = approx_tokens(text)
        if not text or used + cost > token_budget:
            return False
        parts.append(f"[{label}] {text}"); used += cost
        return True
    for k, v in long.recall(user_id, query):
        take("fact", f"{k}: {v}")
    if short.summary():
        take("summary", short.summary())
    recent = []
    for m in reversed(short.history()):
        line = f"{m['role']}: {m['content']}"
        if used + approx_tokens(line) > token_budget:
            break
        recent.append(line); used += approx_tokens(line)
    parts.extend(f"[recent] {l}" for l in reversed(recent))
    return "\n".join(parts)
