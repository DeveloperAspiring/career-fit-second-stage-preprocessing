"""Ground a proposed result. This is not master verification or adoption."""
from .contracts import OWNER, digest, require, sha
from .extraction import parse
from .ingestion import BIND


def lineage(job):
    return {k: job[k] for k in (*BIND, *OWNER, "input_hash")}


def result(job, blocks, answer, allowed, trace, checkpoint_hash):
    claims = []
    for row in parse(answer, set(allowed), 5):
        key = row["source"]
        require(key in blocks, "BAD_CITATION")
        b = blocks[key]
        require(key == b["id"] and job["receipt_no"] == b["rcept_no"]
                and job["version_id"] == b["version_id"] and job["corp_code"] == b["corp_code"]
                and b["text_hash"] == sha(b["text"].encode()), "WRONG_SOURCE")
        claims.append(dict(**row, input_result_id=job["input_result_id"],
                           block_id=f"{b['rcept_no']}:{key}", locator=b["locator"],
                           quote=b["text"], quote_hash=b["text_hash"]))
    require(trace, "NO_TRACE")
    return dict(schema="secondary-result-v1", **lineage(job),
                status="FOUND" if claims else "NO_EVIDENCE", claims=claims,
                semantic_review="REQUIRED", trace=trace, checkpoint_hash=checkpoint_hash)


def verify(candidate, job, blocks, answer, allowed, trace, checkpoint_hash):
    expected = result(job, blocks, answer, allowed, trace, checkpoint_hash)
    require(digest(expected) == digest(candidate), "RESULT_MISMATCH")
