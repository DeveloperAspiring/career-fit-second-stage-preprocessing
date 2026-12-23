"""Test-only provider for 035. Run the checked-out primary submodule in a fresh interpreter."""
import io
import json
from pathlib import Path
import sys
import zipfile

from acceptance import COMMON, EXAMPLES, primary
from secondary.contracts import canonical, decode, require, sha

def load_worker(revision, temporary):
    require(revision == "012", "EXPECTED_CP2_CONTRACT")
    names = ["extract", "filing", "primary_io", "review", "worker", "qwen_client", "primary_message", "checkpoint"]
    for name in names:
        data = (COMMON/"slave/primary"/(name+".py")).read_bytes()
        if name == "primary_message":
            require(Path(primary.__file__).read_bytes().replace(b"\r\n", b"\n") ==
                    data.replace(b"\r\n", b"\n"), "004_DRIFT")
        (temporary/(name+".py")).write_bytes(data)
    sys.path.insert(0, str(temporary))
    import worker
    require(Path(worker.__file__).parent == temporary, "WRONG_PRODUCER")
    return worker


def bind(worker, root, year, xml, previous):
    # These synthetic receipt metadata are inputs. No reference JSONL is consulted.
    receipt = str(year)+"0814999999"
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w") as z:
        z.writestr(zipfile.ZipInfo(receipt+".xml"), xml)
    archive = target.getvalue()
    meta = dict(corp_code="99999999", corp_name="예시모빌리티", stock_code="999999",
                rcept_no=receipt, rcept_dt=receipt[:8], report_nm=f"반기보고서 ({year}.06)",
                period=f"{year}.06", kind="A002", archive_hash=sha(archive), content_hash=sha(xml))
    identity = f"00000000-0000-4000-8000-00000000{year}"
    folder = root/"bindings"/identity
    folder.mkdir(parents=True)
    rules = canonical({"rules": {}})
    prior = None
    if previous is not None:
        prior = sha(previous)
        for name in ("prior.json", "first.json"):
            (folder/name).write_bytes(previous)
    manifest = canonical(dict(metadata=meta, parser="toc-utf8-v1", format="primary-v1",
                              version=year-1925, rights=1, release=1, policy="v1",
                              first=prior, prior=prior, bundle=sha(rules), weights="0"*64, model="Qwen4"))
    for name, blob in [("source.zip", archive), ("manifest.json", manifest), ("rules.json", rules)]:
        (folder/name).write_bytes(blob)
    return primary.encode(dict(type="ASSIGN", version=1, stage="PRIMARY", workerId=2, taskId=year,
                               attemptId=year+100, leaseEpoch=1, manifestId=identity,
                               messageId=f"00000000-0000-4000-8000-00000001{year}",
                               inputHash=worker.fingerprint(identity, manifest),
                               acceptByUs=2051222415000000, leaseUntilUs=2051222700000000))


def read_bundle(folder, assignment, submit, revision):
    primary.require_report_for(submit, assignment)
    require(submit["type"] == "SUBMIT")
    raw = (folder/"artifact.json").read_bytes()
    require(sha(raw) == submit["artifactHash"], "BAD_MANIFEST")
    manifest = decode(raw)
    require(manifest["assignment"] == assignment["payloadHash"] and
            manifest["artifactId"] == submit["artifactId"], "WRONG_SUBMISSION")
    if revision == "012":
        require(manifest["point"] == "CP3" and manifest["format"] == "primary-v1")
        for key, original in (("task", "taskId"), ("attempt", "attemptId"),
                              ("epoch", "leaseEpoch"), ("input", "inputHash")):
            require(manifest[key] == assignment[original], "WRONG_SUBMISSION")
    files = {}
    for name, expected in manifest["files"].items():
        require(name == Path(name).name and name not in (".", "..") and ":" not in name)
        content = (folder/name).read_bytes()
        require(sha(content) == expected, "BAD_FILE")
        files[name] = content
    status = decode(files["validation.json"])
    require(status["complete"] is True and status["input_hash"] == assignment["inputHash"]
            and status["decisions"] == status["candidates"] and not status["issues"], "INCOMPLETE")
    return files


def produce(peer, worker, revision, root, year, source, previous=None):
    raw = bind(worker, root, year, source, previous)
    assignment = primary.decode(raw)
    peer.assertEqual(peer.java(raw, b"P"), raw)
    peer.assertEqual(peer.java(raw), b"INVALID_MESSAGE")
    lookup = json.loads((EXAMPLES/"responses.json").read_bytes())["decisions"]
    reports = []

    def exchange(body):
        msg = primary.decode(body)
        primary.require_report_for(msg, assignment)
        reports.append(msg)
        ack = peer.java(body, b"P")
        primary.require_receipt_for(primary.decode(ack), msg)
        return ack

    def saved(request, remaining):
        require(request["action"] == "review" and remaining() > 0)
        answer = {"include": [], "skip": [], "hold": []}
        for row in request["candidates"]:
            answer[lookup[row["section"].split(" > ")[-1]]].append(row["number"])
        return json.dumps(answer)

    opts = {"checkpoints": True} if revision == "012" else {}
    outcome = worker.execute(raw, root, 2, exchange, ask=saved, clock=lambda: 2051222400000000, **opts)
    peer.assertEqual(outcome, "SUBMIT", reports[-1].get("errorCode"))
    peer.assertEqual([m["type"] for m in reports], ["ACCEPT", "PROGRESS"] +
                     (["CHECKPOINT"] if opts else []) + ["PROGRESS", "SUBMIT"])
    submit = reports[-1]
    directory = root/"attempts"/"2"/str(assignment["attemptId"])/"artifacts"/submit["artifactId"]
    files = read_bundle(directory, assignment, submit, revision)
    peer.assertNotEqual(sha(files["reviewed.jsonl"]), submit["artifactHash"])
    return files, directory, assignment, submit
