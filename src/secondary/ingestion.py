"""Read the master's scoped CP0 projection, never an unscoped lab export."""
from .contracts import assignment, digest, fields, fingerprint, require, sha, decode

BIND = ("corp_code", "receipt_no", "version_id", "input_result_id",
        "input_validity_version", "release_id", "policy_version")
PROFILE = ("encoder", "memory", "generator", "synthesizer", "prompts", "rules")


def ingest(job, read):
    assignment(job)
    manifest = decode(read(job["input_manifest_ref"]))
    fields(manifest, "schema input_stage artifact_ref artifact_hash scope profile route allow_external "
           + " ".join(BIND))
    require(digest(manifest) == job["input_hash"], "INPUT_CHANGED")
    require(manifest["schema"] == "secondary-input-v1" and manifest["input_stage"] == "PRIMARY"
            and all(manifest[k] == job[k] for k in BIND), "WRONG_INPUT")
    fields(manifest["profile"], " ".join(PROFILE))
    for v in manifest["profile"].values():
        fingerprint(v)
    require(manifest["route"] in ("GEMMA", "SOL") and type(manifest["allow_external"]) is bool)
    require(manifest["route"] != "SOL" or manifest["allow_external"], "DENIED")
    raw = read(manifest["artifact_ref"])
    require(sha(raw) == manifest["artifact_hash"], "CORRUPT_INPUT")
    scope = manifest["scope"]
    require(isinstance(scope, list) and scope and all(type(i) is int and i >= 0 for i in scope)
            and sorted(set(scope)) == scope, "BAD_SCOPE")
    lines = raw.splitlines()
    require(scope[-1] < len(lines), "BAD_SCOPE")
    blocks = {}
    for index in scope:
        b = decode(lines[index])
        fields(b, "id corp_code rcept_no version_id corp_name period section text text_hash locator")
        require((b["corp_code"], b["rcept_no"], b["version_id"]) ==
                (job["corp_code"], job["receipt_no"], job["version_id"]), "MIXED_SCOPE")
        key = b["id"]
        require(type(key) is int and 0 <= key < 2**63 and key not in blocks, "BAD_BLOCK_ID")
        require(all(isinstance(b[k], str) and b[k].strip()
                    for k in ("corp_name", "period", "section", "text")), "BAD_TEXT")
        loc = b["locator"]
        fields(loc, "path unit start end")
        require(isinstance(loc["path"], str) and loc["path"].strip()
                and loc["unit"] in ("UTF8_BYTE", "CODEPOINT")
                and type(loc["start"]) is type(loc["end"]) is int
                and 0 <= loc["start"] < loc["end"], "BAD_LOCATOR")
        require(sha(b["text"].encode()) == b["text_hash"], "TEXT_CHANGED")
        blocks[key] = b
    return manifest, blocks
