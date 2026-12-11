"""Day 26 - Event queue on Redis Streams: the backbone for LONG-RUNNING agent work.

Why a queue? An HTTP request should not wait 2 minutes for an agent to finish a report. The API puts an EVENT on a
stream and answers immediately with a job id (HTTP 202). Worker processes read events, do the work, and write the result.

Guarantees we build on top of Streams (they give you the primitives, not the policy):
  * consumer GROUP  : each event goes to exactly ONE worker of the group (work sharing)
  * ACK             : an event stays 'pending' until the worker acknowledges it -> a crashed worker's events are not lost
  * RECLAIM         : another worker can take over events that sat pending too long (XAUTOCLAIM)
  * DEAD-LETTER     : after N failed deliveries park the event in a DLQ stream instead of retrying forever
  * IDEMPOTENT      : delivery is AT-LEAST-ONCE, so handlers must tolerate duplicates (processed-set check)
"""
from __future__ import annotations
import json
import uuid
from typing import Callable


class EventQueue:
    def __init__(self, r, stream: str = "events:agent", group: str = "workers", *, max_deliveries: int = 3,
                 maxlen: int = 10_000, lease_s: int = 60):
        self.r, self.stream, self.group = r, stream, group
        self.dlq, self.max_deliveries, self.maxlen, self.lease_s = f"{stream}:dlq", max_deliveries, maxlen, lease_s
        try:
            r.xgroup_create(stream, group, id="0", mkstream=True)      # create stream + group if missing
        except Exception as e:
            if "BUSYGROUP" not in str(e):
                raise

    def publish(self, event_type: str, payload: dict, event_id: str | None = None) -> str:
        event_id = event_id or str(uuid.uuid4())
        self.r.xadd(self.stream, {"event_id": event_id, "type": event_type, "payload": json.dumps(payload)},
                    maxlen=self.maxlen, approximate=True)             # cap the length so memory cannot grow forever
        return event_id

    def _handle(self, msg_id: str, fields: dict, handler: Callable[[str, dict], None]) -> str:
        """Returns 'ok' | 'duplicate' | 'busy' | 'error'.
        Two markers make at-least-once delivery safe:
          done:<id>        set only AFTER the handler succeeded (24 h)  -> a replay is a harmless duplicate, ack it
          processing:<id>  a short LEASE while a worker runs it         -> a second worker backs off instead of double-running
        If a worker dies mid-handler, only the lease exists; when it expires the event can be reclaimed and run again."""
        event_id = fields["event_id"]
        if self.r.exists(f"done:{self.group}:{event_id}"):
            self.r.xack(self.stream, self.group, msg_id)
            return "duplicate"
        if not self.r.set(f"processing:{self.group}:{event_id}", "1", nx=True, ex=self.lease_s):
            return "busy"                                              # someone else holds the lease; leave it pending
        try:
            handler(fields["type"], json.loads(fields["payload"]))
        except Exception:
            self.r.delete(f"processing:{self.group}:{event_id}")
            return "error"                                              # NOT acked -> stays pending -> will be retried
        self.r.set(f"done:{self.group}:{event_id}", "1", ex=86400)
        self.r.delete(f"processing:{self.group}:{event_id}")
        self.r.xack(self.stream, self.group, msg_id)
        return "ok"

    def consume_once(self, handler: Callable[[str, dict], None], consumer: str = "w1", count: int = 10) -> dict:
        stats = {"ok": 0, "duplicate": 0, "busy": 0, "error": 0}
        resp = self.r.xreadgroup(self.group, consumer, {self.stream: ">"}, count=count)   # only NEW events
        for _stream, messages in resp or []:
            for msg_id, fields in messages:
                stats[self._handle(msg_id, fields, handler)] += 1
        return stats

    def retry_pending(self, handler: Callable[[str, dict], None], consumer: str = "w1", min_idle_ms: int = 0) -> dict:
        """Take over events that were delivered but never acked (crash or error). Past max_deliveries -> DLQ."""
        stats = {"ok": 0, "error": 0, "dead": 0, "duplicate": 0, "busy": 0}
        pending = self.r.xpending_range(self.stream, self.group, min="-", max="+", count=100)
        for p in pending:
            if p["time_since_delivered"] < min_idle_ms:
                continue
            msg_id = p["message_id"]
            if p["times_delivered"] >= self.max_deliveries:
                fields = self.r.xrange(self.stream, msg_id, msg_id)[0][1]
                self.r.xadd(self.dlq, {**fields, "failed_message_id": msg_id, "deliveries": str(p["times_delivered"])})
                self.r.xack(self.stream, self.group, msg_id)
                stats["dead"] += 1
                continue
            claimed = self.r.xclaim(self.stream, self.group, consumer, min_idle_time=min_idle_ms, message_ids=[msg_id])
            for cid, fields in claimed:                                 # claiming also increments times_delivered
                stats[self._handle(cid, fields, handler)] += 1
        return stats

    def dead_letters(self) -> list[dict]:
        return [f for _, f in self.r.xrange(self.dlq)]


# ---------- Pub/Sub, for contrast: fire-and-forget fan-out with NO persistence ----------
def pubsub_demo(r) -> list[str]:
    """Message published BEFORE anyone subscribes is lost forever; only later ones are delivered."""
    r.publish("alerts", "lost: nobody was subscribed yet")
    ps = r.pubsub(ignore_subscribe_messages=True)
    ps.subscribe("alerts")
    ps.get_message(timeout=1.0)                                       # wait for the subscription to be confirmed
    r.publish("alerts", "delivered")
    got = []
    for _ in range(5):                                                # poll briefly; None means "nothing yet"
        m = ps.get_message(timeout=0.2)
        if m:
            got.append(m["data"])
    ps.close()
    return got
