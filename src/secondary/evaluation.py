"""Offline scoring from reviewed claims. No inference or publication."""
from .contracts import digest, fields, matches, require


def evaluate(candidate, targets, review):
    require(candidate["schema"] == "secondary-result-v1")
    require(isinstance(targets, list) and len(targets) == len(set(targets)) == 5
            and all(isinstance(t, str) and t.strip() for t in targets), "BAD_TARGETS")
    rows = candidate["claims"]
    require(isinstance(rows, list) and len(rows) <= 5 and
            candidate["status"] == ("FOUND" if rows else "NO_EVIDENCE"))
    fields(review, "candidate_hash targets_hash judgments")
    require(review["candidate_hash"] == digest(candidate) and review["targets_hash"] == digest(targets),
            "STALE_REVIEW")
    judgments = review["judgments"]
    require(isinstance(judgments, list) and len(judgments) == len(rows), "MISSING_REVIEW")
    direct, staged = set(), set()
    for row, j in zip(rows, judgments):
        fields(j, "claim_hash code note")
        require(j["claim_hash"] == digest(row), "STALE_REVIEW")
        require(matches(j["code"], r"[0-5][DPX][+?-]") and isinstance(j["note"], str)
                and j["note"].strip(), "BAD_VERDICT")
        topic, support, stage = j["code"]
        if topic != "0" and support == "D":
            direct.add(topic)
            if stage == "+":
                staged.add(topic)
    n, t, tp = len(rows), len(targets), len(direct)
    usage = {k: 0 for k in ("text_in", "soft_in", "generated", "elapsed_ms")}
    for call in candidate["trace"]:
        for k in usage:
            require(type(call[k]) is int and call[k] >= 0, "BAD_USAGE")
            usage[k] += call[k]
    return dict(tp=tp, fp=n-tp, fn=t-tp, precision=tp/n if n else None, recall=tp/t,
                f1=2*tp/(n+t), stage_f1=2*len(staged)/(n+t), calls=len(candidate["trace"]),
                generation_usage=usage)
