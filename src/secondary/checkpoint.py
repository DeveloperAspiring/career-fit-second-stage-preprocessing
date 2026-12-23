"""Immutable records under an ACL-protected private root. No user-provided URI access."""
import os
import re
import tempfile
from pathlib import Path
from .citation import lineage
from .contracts import (OWNER, assignment, canonical, decode, fields, fingerprint,
                        identifier, require, sha)
from .extraction import parse
from .retrieval import interleave


class Store:
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        require(self.root.is_dir(), "BAD_ROOT")

    def path(self, name):
        require(isinstance(name, str) and 0 < len(name) <= 512, "BAD_PATH")
        path = self.root
        for part in name.split("/"):
            require(re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9._-]*", part)
                    and not part.endswith("."), "BAD_PATH")
            path /= part
            require(not path.is_symlink() and not path.is_junction()
                    and not path.is_reserved() and path.resolve().is_relative_to(self.root),
                    "BAD_PATH")
        return path

    def read(self, name):
        return self.path(name).read_bytes()

    def put(self, name, raw):
        target = self.path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        f = tempfile.NamedTemporaryFile(dir=target.parent, delete=False)
        tmp = Path(f.name)
        try:
            with f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            try:
                (os.rename if os.name == 'nt' else os.link)(tmp, target)
            except FileExistsError:
                require(target.read_bytes() == raw, "ARTIFACT_CONFLICT")
        finally:
            tmp.unlink(missing_ok=True)


def publish(store, job, payload, point):
    require(point in ("CP2", "CP3"))
    cp2 = point == "CP2"
    version = "secondary-candidates-v1" if cp2 else "secondary-result-v1"
    require(payload["schema"] == version and all(payload[k] == v for k, v in lineage(job).items()))
    name = "results/" + "/".join(job[k] for k in OWNER) + "/" + point + ".json"
    raw = canonical(payload)
    store.put(name, raw)
    return dict(point=point, ordinal=int(cp2), input_hash=job["input_hash"], artifact_ref=name,
                artifact_hash=sha(raw), format_version=version,
                substep="CANDIDATES_READY" if cp2 else "SUBMIT_CANDIDATE")


def validate_bundle(data, job, blocks):
    fields(data, "schema terms ranks groups aliases rows trace " + " ".join(lineage(job)))
    require(data["schema"] == "secondary-candidates-v1" and all(
        data[k] == v for k, v in lineage(job).items() if k not in ("worker_id", "attempt_id", "lease_epoch")),
        "INCOMPATIBLE_CHECKPOINT")
    for k in OWNER:
        identifier(data[k])
    groups, rows, trace = data["groups"], data["rows"], data["trace"]
    terms, ranks = data["terms"], data["ranks"]
    paths = {b["section"] for b in blocks.values()}
    require(all(isinstance(item, list) for item in (terms, ranks, groups, rows, trace))
            and len(terms) == len(ranks) and len(groups) == len(rows)
            and len(trace) == len(paths)+len(groups), "BAD_CHECKPOINT")
    for t, rank in zip(terms, ranks):
        fields(t, "term paths")
        require(isinstance(t["term"], str) and 2 <= len(t["term"]) <= 110 and t["paths"]
                and set(t["paths"]) <= paths and all(type(k) is int for k in rank) and len(rank) ==
                len(set(rank)) == min(6, len(blocks)) and set(rank) <= blocks.keys())
    aliases = {}
    roots = {}
    for key in interleave(ranks):
        root = roots.setdefault("".join(blocks[key]["text"].split()), key)
        aliases.setdefault(str(root), []).append(key)
    require(aliases == data["aliases"] and sorted(k for g in groups for k in g["ids"])
            == sorted(roots.values()), "BAD_ALIASES")
    for group, claims in zip(groups, rows):
        fields(group, "ids queries text_in")
        require(all(type(k) is int for k in group["ids"]) and isinstance(claims, list))
        require(0 < len(group["ids"]) <= 20 and len(claims) <= 2)
        for c in claims:
            fields(c, "source text")
            require(type(c["source"]) is int and isinstance(c["text"], str))
            require(parse(f"[{c['source']}] {c['text']}", group["ids"], 1) == [c], "BAD_CANDIDATE")
    for i, call in enumerate(trace):
        fields(call, "stage prompt_hash answer_hash text_in soft_in generated elapsed_ms")
        require(call["stage"] == ("KEYWORDS" if i < len(paths) else "GROUP"))
        require(all(type(call[k]) is int and call[k] >= 0
                    for k in ("soft_in", "text_in", "generated", "elapsed_ms"))
                and call["soft_in"] == (16 if i < len(paths) else 0)
                and 0 < call["generated"] <= (180 if i < len(paths) else 208)
                and 0 < call["text_in"] <= 8192 - call["generated"] - call["soft_in"])
        fingerprint(call["prompt_hash"])
        fingerprint(call["answer_hash"])
    return data


def restore(store, job, blocks):
    cp = assignment(job)["resume"]
    require(cp, "NO_CHECKPOINT")
    raw = store.read(cp["artifact_ref"])
    require(sha(raw) == cp["artifact_hash"], "CORRUPT_CHECKPOINT")
    data = validate_bundle(decode(raw), job, blocks)
    require(data["lease_epoch"] == cp["producer_lease_epoch"] and
            data["attempt_id"] != job["attempt_id"], "UNSAFE_RESUME")
    return data
