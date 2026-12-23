"""004-style external frames for the local 019 protocol. No DB or inference."""
from datetime import UTC, datetime
from uuid import UUID, uuid5
from . import wire004
from .contracts import (assignment, canonical, decode, instant, require, sha, validate_report)

NAMESPACE = UUID("d2d40569-0a45-4dc2-b456-aac4e6d8f693")
OWNER_MAP = {"workerId": "worker_id", "taskId": "task_id",
             "attemptId": "attempt_id", "leaseEpoch": "lease_epoch"}


def micros(value):
    dt = instant(value) - datetime(1970, 1, 1, tzinfo=UTC)
    return (dt.days * 86400 + dt.seconds) * 1_000_000 + dt.microseconds


def context(job):
    return dict(version=1, stage="SECONDARY", inputHash=job["input_hash"],
                **{outside: int(job[inside]) for outside, inside in OWNER_MAP.items()})


def assign_frame(job, manifest_id, message_id):
    assignment(job)
    frame = dict(context(job), type="ASSIGN", manifestId=manifest_id, messageId=message_id,
                 acceptByUs=micros(job["accept_by"]), leaseUntilUs=micros(job["lease_until"]))
    if job["resume"]:
        frame["resumeId"] = int(job["resume"]["checkpoint_id"])
    return wire004.encode(frame)


def error_class(code):
    return wire004.ERROR_CLASSES.get(code, "INPUT_INVALID")


class Bridge:
    def __init__(self, store, journal):
        self.store, self.journal = store, journal

    def receive(self, raw):
        require(len(raw) <= 4096)
        obj = decode(raw)
        require(isinstance(obj, dict))
        if obj.get("schema") in ("secondary-revoke-v1", "secondary-renew-v1"):
            return obj
        frame = wire004.decode(raw)
        if frame["type"] == "ASSIGN":
            job = assignment(decode(self.store.read(f"bindings/{frame['manifestId']}.json")))
            expected = assign_frame(job, frame["manifestId"], frame["messageId"])
            require(dict(frame) == dict(wire004.decode(expected)), "CONTEXT_MISMATCH")
            lease = self.journal.lease(job)
            self.journal.store.put(lease + ".assignment", canonical(job))
            return job
        require(frame["type"] == "RECEIPT", "INVALID_MESSAGE")
        key = self.journal.key(frame["messageId"])
        msg = validate_report(decode(self.journal.store.read(key + ".json")))
        original = wire004.decode(self.journal.store.read(key + ".wire"))
        wire004.require_receipt_for(frame, original)
        require(msg["message_id"] == original["messageId"] and
                msg["message_type"] == original["type"], "CONTEXT_MISMATCH")
        return dict(schema="secondary-ack-v1", worker_id=msg["worker_id"],
                    message_id=msg["message_id"], payload_hash=msg["payload_hash"],
                    decision=frame["decision"])

    def send(self, msg):
        if msg["schema"] == "secondary-control-v1":
            return canonical(msg)
        validate_report(msg)
        private = self.journal.store
        key = self.journal.key(msg["message_id"]) + ".wire"
        job = assignment(decode(private.read(self.journal.lease(msg) + ".assignment")))
        require(all(job[k] == msg[k] for k in OWNER_MAP.values()), "CONTEXT_MISMATCH")
        kind, body = msg["message_type"], msg["body"]
        data = dict(context(job), type=kind, messageId=msg["message_id"])
        if kind == "PROGRESS":
            data.update(progressSeq=int(body["progress_seq"]), substep=body["substep"])
        elif kind == "ERROR":
            detail = body["code"] if body["code"] in wire004.ERROR_CLASSES else "INVALID_CONTRACT"
            # Never change an already persisted receipt hash on upgrade.
            if private.path(key).exists() and "errorDetail" not in wire004.decode(private.read(key)):
                require(private.read(self.journal.key(msg["message_id"]) + ".json") == canonical(msg),
                        "MESSAGE_CONFLICT")
                data["errorCode"] = ("INPUT_INVALID" if detail in {
                    "BAD_CITATION", "TOO_MANY_CLAIMS", "AMBIGUOUS_SOURCE", "INVALID_USAGE"
                } else error_class(detail))
            else:
                step = body["substep"]
                data.update(errorCode=error_class(detail), errorDetail=detail,
                            errorStep=step if wire004.valid_step(step) else "UNKNOWN")
        elif kind in ("CHECKPOINT", "SUBMIT"):
            require(body["input_hash"] == job["input_hash"], "CONTEXT_MISMATCH")
            artifact = str(uuid5(NAMESPACE, msg["worker_id"] + "/" + msg["message_id"]))
            data.update(artifactId=artifact, artifactHash=body["artifact_hash"])
            if kind == "CHECKPOINT":
                data["ordinal"] = body["ordinal"]
            if not private.path(key).exists():
                blob = self.store.read(body["artifact_ref"])
                require(sha(blob) == body["artifact_hash"], "CORRUPT_ARTIFACT")
                self.store.put(f"artifacts/{artifact}.json", blob)
        raw = wire004.encode(data)
        if private.path(key).exists():
            require(private.read(key) == raw, "MESSAGE_CONFLICT")
        else:
            private.put(key, raw)
        return raw
