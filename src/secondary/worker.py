"""Single-slot lease state. Master ACKs and DB time remain authoritative."""
from datetime import UTC, datetime
from threading import RLock

from .contracts import OWNER, assignment, canonical, decode, identifier, instant, report, require


class Worker:
    def __init__(self, worker_id, now=lambda: datetime.now(UTC)):
        identifier(worker_id)
        self.worker_id = worker_id
        self.now = now
        self.lock = RLock()
        self.current = None
        self.epochs = {}
        self.state = "IDLE"

    def control(self, kind):
        require(kind in ("REGISTER", "HEARTBEAT"))
        return dict(schema="secondary-control-v1", worker_id=self.worker_id,
                    stage="SECONDARY", message_type=kind)

    def accept(self, data):
        a = assignment(decode(canonical(data)))
        with self.lock:
            require(a["worker_id"] == self.worker_id, "NOT_OWNER")
            if self.current == a:
                self.guard()
                require(self.state == "ACCEPTING", "ALREADY_STARTED")
                return self.acceptance
            require(self.state == "IDLE", "WORKER_BUSY")
            require(int(a["lease_epoch"]) > self.epochs.get(a["task_id"], 0), "STALE")
            deadline = min(instant(a[k]) for k in ("accept_by", "lease_until", "run_until"))
            require(self.now() < deadline, "EXPIRED")
            self.current = a
            self.epochs[a["task_id"]] = int(a["lease_epoch"])
            self.acceptance = report(a, "ACCEPT", {})
            self.seq = 0
            self.progress = {}
            self.state = "ACCEPTING"
            self.until = deadline
            return self.acceptance

    def owned(self, envelope):
        require(self.current and all(envelope.get(k) == self.current[k] for k in OWNER), "STALE")

    def start(self, ack):
        with self.lock:
            self.guard()
            require(self.state == "ACCEPTING" and ack["decision"] == "ACCEPTED"
                    and all(ack.get(k) == self.acceptance[k] for k in
                            ("worker_id", "message_id", "payload_hash")), "BAD_ACK")
            self.until = min(instant(self.current[k]) for k in ("lease_until", "run_until"))
            self.state = "EXECUTING"

    def guard(self):
        with self.lock:
            require(self.state in ("ACCEPTING", "EXECUTING"), "STALE")
            require(self.now() < self.until, "EXPIRED")

    def emit(self, kind, body):
        with self.lock:
            self.guard()
            require(self.state == "EXECUTING" and kind != "ACCEPT")
            if kind == "PROGRESS":
                step, n = body["substep"], body["processed"]
                require(n > self.progress.get(step, -1), "NO_PROGRESS")
                body = dict(body, progress_seq=str(self.seq + 1))
            msg = report(self.current, kind, body)
            if kind == "PROGRESS":
                self.seq += 1
                self.progress[step] = n
            if kind in ("ERROR", "SUBMIT"):
                self.state = "REPORTED"
            return msg

    def release(self, envelope):
        with self.lock:
            self.owned(envelope)
            self.current = None
            self.state = "IDLE"
