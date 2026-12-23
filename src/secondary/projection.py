"""Trusted CP4 projection and worker-side integrity checks for the 034 profile."""
from xml.etree import ElementTree
from .contracts import Fault, canonical, decode, digest, fields, require, sha
from .ingestion import BIND, ingest


def normalized_fragment(raw):
    # Supported 009 profile: isolated UTF-8 P and TABLE elements with no declarations.
    require(b"<!" not in raw and b"<?" not in raw, "BAD_SOURCE")
    try:
        node = ElementTree.fromstring(raw.decode("utf8"))
    except (UnicodeError, ElementTree.ParseError):
        raise Fault("BAD_SOURCE") from None

    def text(element):
        return " ".join("".join(element.itertext()).split())

    if node.tag == "P":
        return text(node)
    require(node.tag == "TABLE", "UNSUPPORTED_SOURCE")
    rows = []
    for row in node.iter("TR"):
        cells = [text(c) for c in row if c.tag in ("TH", "TD")]
        require(cells, "BAD_TABLE")
        rows.append(" | ".join(cells))
    require(rows, "BAD_TABLE")
    return " / ".join(rows)


def eligible(job, current):
    fields(current, "stage status is_current validity corp_code receipt_no version_id "
           "input_result_id input_validity_version reviewed_hash source_hash index_hash")
    require(current["stage"] == "PRIMARY" and current["status"] == "DONE"
            and current["is_current"] is True and current["validity"] == "VALID"
            and all(job[k] == current[k] for k in ("corp_code", "receipt_no", "version_id",
                    "input_result_id", "input_validity_version")), "NOT_ELIGIBLE")


def verify_projection(store, job, manifest, blocks):
    """Recheck the pinned files only. Current authorization still belongs to the master."""
    root = manifest["artifact_ref"].rpartition("/")[0]
    current = decode(store.read(f"{root}/current.json"))
    eligible(job, current)
    require(root == f"inputs/{digest(current)}" and manifest["artifact_ref"] == f"{root}/blocks.jsonl",
            "INPUT_CHANGED")
    index = decode(store.read(f"{root}/index.json"))
    source = store.read(f"{root}/source.xml")
    require(digest(index) == current["index_hash"] and sha(source) == current["source_hash"]
            and set(index) == {f"{job['receipt_no']}:{n}" for n in blocks}, "SOURCE_CHANGED")
    for n, row in blocks.items():
        info = index[f"{job['receipt_no']}:{n}"]
        start, end = info["start"], info["end"]
        loc = dict(path=f"{root}/source.xml", unit="UTF8_BYTE", start=start, end=end)
        part = source[start:end]
        require(row["locator"] == loc and 0 <= start < end <= len(source)
                and row["text_hash"] == info["text_hash"] and sha(part) == info["fragment_hash"]
                and normalized_fragment(part) == row["text"], "BAD_SOURCE")


def project(store, job, current, reviewed, source, index, profile, route="GEMMA", allow_external=False):
    """Publisher only. Inputs must come from the authorized master."""
    eligible(job, current)
    require(sha(reviewed) == current["reviewed_hash"] and sha(source) == current["source_hash"]
            and digest(index) == current["index_hash"], "SOURCE_CHANGED")
    require(isinstance(index, dict) and index, "MISSING_INDEX")
    proof = digest(current)
    root = f"inputs/{proof}"
    selected, origin, seen = [], [], set()
    for offset, line in enumerate(reviewed.splitlines()):
        row = decode(line)
        require(isinstance(row, dict) and "rcept_no" in row, "BAD_ROW")
        if row["rcept_no"] != job["receipt_no"]:
            continue
        n = row.get("id")
        require(type(n) is int and n > 0 and row.get("corp_code") == job["corp_code"]
                and row.get("block_id") == f"{job['receipt_no']}:{n}", "BAD_BLOCK")
        key = row["block_id"]
        require(key in index and key not in seen, "BAD_INDEX")
        seen.add(key)
        entry = index[key]
        fields(entry, "start end fragment_hash text_hash")
        start, end = entry["start"], entry["end"]
        require(type(start) is type(end) is int and 0 <= start < end <= len(source), "BAD_RANGE")
        fragment = source[start:end]
        require(sha(fragment) == entry["fragment_hash"] and isinstance(row.get("text"), str)
                and sha(row["text"].encode()) == entry["text_hash"]
                and normalized_fragment(fragment) == row["text"], "BAD_SOURCE")
        require(all(k in row for k in ("corp_name", "period", "section")), "BAD_ROW")
        projected = {k: row[k] for k in ("id", "corp_code", "rcept_no", "corp_name",
                                          "period", "section", "text")}
        projected.update(version_id=job["version_id"], text_hash=entry["text_hash"],
                         locator=dict(path=f"{root}/source.xml", unit="UTF8_BYTE", start=start, end=end))
        selected.append(canonical(projected) + b"\n")
        origin.append(dict(block_id=key, reviewed_line=offset, reason=row.get("reason"),
                           referenced_by=row.get("referenced_by", []), review_key=row.get("review_key")))
    require(seen == set(index) and all(isinstance(o["referenced_by"], list) and
            set(o["referenced_by"]) <= seen for o in origin), "INCOMPLETE_SCOPE")
    raw = b"".join(selected)
    manifest = dict(schema="secondary-input-v1", input_stage="PRIMARY",
                    **{k: job[k] for k in BIND}, artifact_ref=f"{root}/blocks.jsonl",
                    artifact_hash=sha(raw), scope=list(range(len(selected))),
                    profile=profile, route=route, allow_external=allow_external)
    ref = f"{root}/{digest(manifest)}.json"
    result = dict(job, input_hash=digest(manifest), input_manifest_ref=ref)
    files = {ref: canonical(manifest), manifest["artifact_ref"]: raw,
             f"{root}/source.xml": source, f"{root}/index.json": canonical(index),
             f"{root}/current.json": canonical(current), f"{root}/origin.json": canonical(origin)}
    ingest(result, files.__getitem__)
    for path, content in files.items():
        store.put(path, content)
    return result
