"""Per-installation durable report journal. One writer per private state directory."""
from .contracts import (OWNER, Fault, canonical, decode, identifier, matches, require,
                        validate_report)


def failure(exc, substep, job):
    if isinstance(exc, TimeoutError):
        code = "TIMEOUT"
    elif isinstance(exc, OSError):
        code = "ARTIFACT_IO"
    elif isinstance(exc, Fault) and str(exc) in {
        "BAD_VECTOR", "BAD_MASK", "BAD_MEMORY", "PROFILE_MISMATCH", "DENIED", "CORRUPT_INPUT",
        "BAD_SCOPE", "BAD_LOCATOR", "MIXED_SCOPE", "TEXT_CHANGED", "INPUT_CHANGED", "WRONG_INPUT",
        "EMPTY_RESPONSE", "BAD_TERM", "TRUNCATED", "CONTEXT_LIMIT", "BAD_CITATION", "BAD_PATH",
        "TOO_MANY_CLAIMS", "AMBIGUOUS_SOURCE", "BAD_CHECKPOINT", "INCOMPATIBLE_CHECKPOINT",
        "CORRUPT_CHECKPOINT", "UNSAFE_RESUME", "ARTIFACT_CONFLICT", "BAD_BLOCK_ID",
    }:
        code = str(exc)
    elif isinstance(exc, Fault):
        code = "INVALID_CONTRACT"
    else:
        code = "PROCESSING_FAILED"
    return dict(code=code, substep=substep,
                last_checkpoint_id=(job["resume"] or {}).get("checkpoint_id"))


class Journal:
    def __init__(self, store, worker_id):
        identifier(worker_id)
        self.store = store
        self.worker_id = worker_id
        self.prefix = "journal/" + worker_id + "/"

    def key(self, mid):
        require(matches(mid, "[0-9a-f-]{36}"), "BAD_ACK")
        return self.prefix + mid

    def lease(self, job):
        for key in OWNER:
            identifier(job[key])
        require(job["worker_id"] == self.worker_id, "NOT_OWNER")
        return self.prefix + "leases/" + job["task_id"] + "-" + job["lease_epoch"]

    def claim(self, job, message):
        require(message["message_type"] == "ACCEPT")
        self.store.put(self.lease(job) + ".claim", canonical(message))

    def cancel(self, job):
        self.store.put(self.lease(job) + ".cancel", b"1")

    def cancelled(self, job):
        return self.store.path(self.lease(job) + ".cancel").exists()

    def save(self, msg):
        validate_report(msg)
        require(not self.cancelled(msg), "STALE")
        key = self.key(msg["message_id"])
        self.store.put(key + ".json", canonical(msg))

    def pending(self):
        folder = self.store.path(self.prefix[:-1])
        reports = []
        for file in folder.glob("*.json"):
            key = self.key(file.stem)
            if self.store.path(key + ".ack").exists():
                continue
            msg = validate_report(decode(self.store.read(key + ".json")))
            require(msg["message_id"] == file.stem)
            if not self.cancelled(msg):
                reports.append(msg)
        order = ["ACCEPT", "PROGRESS", "CHECKPOINT", "SUBMIT", "ERROR"]
        return sorted(reports, key=lambda r: (order.index(r["message_type"]),
                                             int(r["body"].get("progress_seq", 0))))

    def confirm(self, ack):
        key = self.key(ack.get("message_id"))
        msg = validate_report(decode(self.store.read(key + ".json")))
        require(ack.get("decision") in ("ACCEPTED", "STALE", "REJECTED") and
                self.worker_id == msg["worker_id"] and all(ack.get(k) == msg[k] for k in
                ("worker_id", "message_id", "payload_hash")), "BAD_ACK")
        self.store.put(key + ".ack", ack["decision"].encode("ascii"))
        return msg
