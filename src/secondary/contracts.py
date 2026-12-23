"""Transport-independent secondary-v1 envelope validators."""
import hashlib
import json
import re
from datetime import datetime
from uuid import UUID, uuid4


class Fault(ValueError):
    """Safe code, never a serialized upstream exception."""


def require(condition, code="INVALID_CONTRACT"):
    if not condition:
        raise Fault(code)


def fields(obj, names):
    require(type(obj) is dict and obj.keys() == set(names.split()))


def matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def identifier(value):
    require(matches(value, r"[1-9][0-9]{0,18}") and int(value) <= 2**63 - 1)


def fingerprint(value):
    require(matches(value, r"[0-9a-f]{64}"))


def reference(value):
    require(isinstance(value, str) and 0 < len(value) <= 512 and value.isprintable())


def instant(value):
    require(matches(value, r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z"))
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise Fault("INVALID_TIME") from None


def _pairs(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "DUPLICATE_KEY")
    return result


def _invalid(_):
    raise Fault("INVALID_JSON_NUMBER")


def decode(raw):
    try:
        return json.loads(raw.decode("utf8"), object_pairs_hook=_pairs,
                          parse_float=_invalid, parse_constant=_invalid)
    except Fault:
        raise
    except (ValueError, RecursionError):
        raise Fault("INVALID_JSON") from None


def _check_json(value):
    if isinstance(value, dict):
        for k, v in value.items():
            require(isinstance(k, str))
            _check_json(v)
    elif isinstance(value, list):
        for item in value:
            _check_json(item)
    else:
        require(type(value) in (int, str, bool, type(None)), "INVALID_JSON_TYPE")


def canonical(value):
    _check_json(value)
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf8")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def digest(obj):
    return sha(canonical(obj))


OWNER = ("worker_id", "task_id", "attempt_id", "lease_epoch")


def assignment(a):
    fields(a, "schema stage worker_id task_id attempt_id lease_epoch corp_code receipt_no "
           "version_id input_result_id input_validity_version input_manifest_ref input_hash "
           "release_id policy_version accept_by lease_until run_until resume")
    require(a["schema"] == "secondary-assignment-v1" and a["stage"] == "SECONDARY")
    for key in (*OWNER, "version_id", "input_result_id", "input_validity_version", "release_id"):
        identifier(a[key])
    require(matches(a["corp_code"], "[0-9]{8}") and matches(a["receipt_no"], "[0-9]{14}"))
    require(matches(a["policy_version"], r"[\w.-]{1,64}"))
    reference(a["input_manifest_ref"])
    fingerprint(a["input_hash"])
    for k in ("accept_by", "lease_until", "run_until"):
        instant(a[k])
    require(instant(a["accept_by"]) <= min(instant(a[k]) for k in ("lease_until", "run_until")),
            "INVALID_DEADLINE")
    cp = a["resume"]
    if cp is not None:
        fields(cp, "checkpoint_id point substep producer_lease_epoch artifact_ref artifact_hash format_version")
        identifier(cp["checkpoint_id"])
        identifier(cp["producer_lease_epoch"])
        require(cp["point"] == "CP2" and cp["substep"] == "CANDIDATES_READY"
                and cp["format_version"] == "secondary-candidates-v1"
                and int(cp["producer_lease_epoch"]) < int(a["lease_epoch"]), "UNSAFE_RESUME")
        reference(cp["artifact_ref"])
        fingerprint(cp["artifact_hash"])
    return a


def validate_report(msg):
    fields(msg, "schema worker_id task_id attempt_id lease_epoch message_id message_type body payload_hash")
    require(msg["schema"] == "secondary-report-v1")
    for k in OWNER:
        identifier(msg[k])
    mid = msg["message_id"]
    require(matches(mid, r"[0-9a-f-]{36}"))
    try:
        parsed = UUID(mid)
    except ValueError:
        raise Fault("INVALID_UUID") from None
    require(str(parsed) == mid and parsed.int > 0)
    kind, b = msg["message_type"], msg["body"]
    if kind == "ACCEPT":
        fields(b, "")
    elif kind == "PROGRESS":
        fields(b, "substep progress_seq processed total")
        identifier(b["progress_seq"])
        require(type(b["processed"]) is int and type(b["total"]) is int
                and 0 <= b["processed"] <= b["total"])
    elif kind == "ERROR":
        fields(b, "substep code last_checkpoint_id")
        require(matches(b["code"], "[A-Z0-9_]{1,64}"))
        if b["last_checkpoint_id"] is not None:
            identifier(b["last_checkpoint_id"])
    elif kind in ("CHECKPOINT", "SUBMIT"):
        fields(b, "point ordinal substep input_hash artifact_ref artifact_hash format_version")
        for k in ("input_hash", "artifact_hash"):
            fingerprint(b[k])
        reference(b["artifact_ref"])
        require(type(b["ordinal"]) is int)
        if kind == "CHECKPOINT":
            require(b["point"] == "CP2" and 0 < b["ordinal"] <= 2**32 - 1
                    and b["substep"] == "CANDIDATES_READY"
                    and b["format_version"] == "secondary-candidates-v1")
        else:
            require(b["point"] == "CP3" and b["ordinal"] == 0
                    and b["substep"] == "SUBMIT_CANDIDATE"
                    and b["format_version"] == "secondary-result-v1")
    else:
        raise Fault("UNKNOWN_REPORT")
    if kind != "ACCEPT":
        require(matches(b["substep"], "[A-Z0-9_]{1,64}"))
    require(msg["payload_hash"] == digest({k: v for k, v in msg.items() if k != "payload_hash"}),
            "PAYLOAD_MISMATCH")
    return msg


def report(a, kind, body, mid=None):
    msg = {k: a[k] for k in OWNER}
    msg.update(schema="secondary-report-v1", message_type=kind, message_id=mid or str(uuid4()), body=body)
    msg["payload_hash"] = digest(msg)
    return validate_report(msg)
