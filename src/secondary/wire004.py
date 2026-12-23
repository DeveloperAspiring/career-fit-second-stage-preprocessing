"""Wire v1 for secondary jobs. Based on 004 42994b5 primary_message. No transport, storage or inference."""
import hashlib
import json
import re
from types import MappingProxyType

_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_HASH = re.compile(r"[0-9a-f]{64}")
_CONTEXT = {"taskId", "workerId", "attemptId", "leaseEpoch", "inputHash"}
_BASE = _CONTEXT | {"version", "messageId", "stage", "type"}
_EXTRA = {
    "ASSIGN": {"manifestId", "acceptByUs", "leaseUntilUs"},
    "ACCEPT": set(),
    "PROGRESS": {"progressSeq", "substep"},
    "CHECKPOINT": {"artifactId", "artifactHash", "ordinal"},
    "SUBMIT": {"artifactId", "artifactHash"},
    "ERROR": {"errorCode"},
    "RECEIPT": {"decision", "reportHash"},
}
_REPORTS = _EXTRA.keys() - {"ASSIGN", "RECEIPT"}
_CHOICES = {
    "stage": {"SECONDARY"},
    "substep": {"INPUT_READY", "EMBEDDED", "TERMS_READY", "GROUPS_READY", "EXTRACT", "RESTORED"},
    "errorCode": {"INPUT_INVALID", "ARTIFACT_UNAVAILABLE", "MODEL_UNAVAILABLE", "INTERNAL"},
    "decision": {"ACCEPTED", "REJECTED", "STALE"},
}


# Only these local diagnostics can enter a hashed receipt or operational log.
ERROR_CLASSES = {
    code: category
    for category, codes in {
        "MODEL_UNAVAILABLE": "TIMEOUT EMPTY_RESPONSE TRUNCATED BAD_VECTOR BAD_MASK BAD_MEMORY PROFILE_MISMATCH BAD_TERM CONTEXT_LIMIT BAD_CITATION AMBIGUOUS_SOURCE TOO_MANY_CLAIMS INVALID_USAGE",
        "ARTIFACT_UNAVAILABLE": "ARTIFACT_IO ARTIFACT_CONFLICT CORRUPT_CHECKPOINT BAD_PATH",
        "INPUT_INVALID": "DENIED CORRUPT_INPUT BAD_SCOPE BAD_LOCATOR MIXED_SCOPE TEXT_CHANGED INPUT_CHANGED WRONG_INPUT BAD_CHECKPOINT INCOMPATIBLE_CHECKPOINT UNSAFE_RESUME BAD_BLOCK_ID BAD_ALIASES BAD_CANDIDATE INVALID_CONTRACT",
        "INTERNAL": "PROCESSING_FAILED",
    }.items() for code in codes.split()
}
ERROR_STEPS = frozenset("UNKNOWN READ_INPUT INPUT_READY RESTORE RESTORED EMBED EMBEDDED KEYWORDS TERMS_READY RETRIEVE GROUPS_READY EXTRACT CHECKPOINT SYNTHESIZE CITATION".split())


class Invalid(ValueError):
    """Only a fixed error code may cross this boundary."""


def _require(ok, code="INVALID_MESSAGE"):
    if not ok:
        raise Invalid(code)


def valid_step(step):
    return type(step) is str and (step in ERROR_STEPS or bool(re.fullmatch(r"EXTRACT_[1-9][0-9]{0,5}", step)))


def _validate(data):
    kind = data.get("type")
    _require(type(kind) is str and kind in _EXTRA)
    keys = _BASE | _EXTRA[kind]
    if kind == "ASSIGN" and "resumeId" in data:
        keys.add("resumeId")
    if kind == "ERROR" and "errorDetail" in data:
        keys.update(("errorDetail", "errorStep"))
        detail, step = data["errorDetail"], data.get("errorStep")
        _require(type(detail) is str and detail in ERROR_CLASSES and
                 data.get("errorCode") == ERROR_CLASSES[detail])
        _require(valid_step(step))
    _require(data.keys() == keys)
    for key, value in data.items():
        if key in _CHOICES:
            _require(type(value) is str and value in _CHOICES[key])
        elif key in {"messageId", "manifestId", "artifactId"}:
            _require(type(value) is str and _ID.fullmatch(value))
        elif key in {"inputHash", "artifactHash", "reportHash"}:
            _require(type(value) is str and _HASH.fullmatch(value))
        elif key not in {"type", "errorDetail", "errorStep"}:
            _require(type(value) is int and 0 < value < 2**63)
    _require(data["version"] == 1)
    if kind == "ASSIGN":
        _require(data["acceptByUs"] <= data["leaseUntilUs"])
    if kind == "CHECKPOINT":
        _require(data["ordinal"] < 2**32)


def _canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def encode(fields):
    """Encode the application fields without payloadHash."""
    data = dict(fields)
    _validate(data)
    data["payloadHash"] = hashlib.sha256(_canonical(data)).hexdigest()
    return _canonical(data)


def _object(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _reject_number(_):
    raise Invalid("INVALID_MESSAGE")


def decode(raw):
    """Validate a complete frame and return immutable fields, including payloadHash."""
    _require(type(raw) is bytes and 0 < len(raw) <= 4096)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_object,
                          parse_constant=_reject_number, parse_float=_reject_number)
    except (ValueError, RecursionError):
        raise Invalid("INVALID_MESSAGE") from None
    _require(type(data) is dict)
    digest = data.pop("payloadHash", None)
    _require(type(digest) is str and _HASH.fullmatch(digest))
    _validate(data)
    _require(hashlib.sha256(_canonical(data)).hexdigest() == digest, "PAYLOAD_MISMATCH")
    data["payloadHash"] = digest
    return MappingProxyType(data)


def _same_context(a, b):
    return all(a[key] == b[key] for key in _CONTEXT)


def require_report_for(report, assignment):
    _require(report["type"] in _REPORTS and assignment["type"] == "ASSIGN"
             and _same_context(report, assignment), "CONTEXT_MISMATCH")


def require_receipt_for(receipt, report):
    _require(receipt["type"] == "RECEIPT" and report["type"] in _REPORTS
             and _same_context(receipt, report) and receipt["messageId"] == report["messageId"]
             and receipt["reportHash"] == report["payloadHash"], "CONTEXT_MISMATCH")


def is_replay_of(report, previous):
    _require(report["type"] in _REPORTS and previous["type"] in _REPORTS, "CONTEXT_MISMATCH")
    if (report["workerId"], report["messageId"]) != (previous["workerId"], previous["messageId"]):
        return False
    _require(report["payloadHash"] == previous["payloadHash"], "MESSAGE_CONFLICT")
    return True
