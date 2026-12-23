"""Run from anywhere in the workspace. Only synthetic fixtures and offline Java dependencies."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

BASE = Path(__file__).resolve().parents[2]
WORKSPACE = BASE.parent.parent
COMMON = Path(os.environ.get("DART_004", WORKSPACE))
EXAMPLES = Path(os.environ.get("DART_EXAMPLES", COMMON/"slave/primary/examples"))
sys.path[:0] = [str(COMMON/"slave/primary"), str(BASE/"src"), str(BASE/"tests")]
import primary_message as primary
from sample import job
from stub_backend import Scripted
from secondary import wire004
from secondary.checkpoint import Store
from secondary.contracts import canonical, decode, digest, sha
from secondary.ingestion import ingest
from secondary.interop import assign_frame
from secondary.projection import project, normalized_fragment


def uid():
    return str(uuid4())


def compile_peer(classes):
    repo = Path(os.environ.get("DART_M2", Path.home()/".m2/repository"))
    jars = [repo/"tools/jackson/core"/f"jackson-{n}/3.1.7/jackson-{n}-3.1.7.jar"
            for n in ("core", "databind")]
    jars.append(repo/"com/fasterxml/jackson/core/jackson-annotations/2.21/jackson-annotations-2.21.jar")
    if not all(j.is_file() for j in jars):
        raise RuntimeError("Offline Jackson dependencies missing")
    cp = os.pathsep.join(map(str, [classes, *jars]))
    sources = [COMMON/"common/src/main/java/kr/dartbatch/common/PrimaryMessage.java",
               BASE/"interop/java/kr/dartbatch/secondary/SecondaryMessage.java",
               BASE/"interop/test/MasterPeer.java"]
    subprocess.run(["javac", "-proc:none", "--release", "21", "-encoding", "UTF-8", "-cp", cp,
                    "-d", classes, *sources], check=True, timeout=30)
    return cp


def synthetic_index(xml):
    # Known positions for the pinned synthetic XML only. Real indices come from 009.
    matches = list(re.finditer(rb"<P>.*?</P>|<TABLE>.*?</TABLE>", xml, re.S))
    if len(matches) != 6:
        raise ValueError("SYNTHETIC_XML_CHANGED")
    index = {}
    for n in (1, 2, 3, 6, 4):
        fragment = matches[n-1]
        index[f"20260814999999:{n}"] = dict(
            start=fragment.start(), end=fragment.end(), fragment_hash=sha(fragment[0]),
            text_hash=sha(normalized_fragment(fragment[0]).encode()))
    return index


class ProcessHarness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.cp = compile_peer(tmp.name)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.state, self.data = root/"state", root/"data"
        self.data.mkdir()
        self.state.mkdir()
        self.store = Store(self.data)
        self.peer = self.start(["java", "-cp", self.cp, "MasterPeer"])

    def start(self, args):
        p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             env=dict(os.environ, PYTHONPATH=os.pathsep.join(
                                 [str(BASE/"src"), str(BASE/"tests")])))
        def close():
            if p.poll() is None:
                p.kill()
            p.communicate(timeout=10)
        self.addCleanup(close)
        return p

    def send(self, p, raw):
        p.stdin.write(raw + b"\n")
        p.stdin.flush()

    def read(self, p):
        line = p.stdout.readline()
        self.assertTrue(line, f"EOF {p.poll()}")
        return line.rstrip(b"\r\n")

    def java(self, raw, mode=b"S"):
        self.send(self.peer, mode+b" "+raw)
        return self.read(self.peer)

    def worker(self):
        p = self.start([sys.executable, "-B", "-m", "secondary", "--wire", "004",
                        "--worker", "21", "--backend", "stub_backend",
                        "--artifacts", self.data, "--state", self.state])
        self.assertEqual(decode(self.read(p))["message_type"], "REGISTER")
        return p

    def bind(self, a):
        mid = uid()
        self.store.put("bindings/"+mid+".json", canonical(a))
        raw = assign_frame(a, mid, uid())
        self.assertEqual(self.java(raw), raw)
        return raw

    def submit_and_resume(self, a, blocks):
        p = self.worker()
        checkpoint = None
        for resumed in (False, True):
            if resumed:
                a = dict(a, lease_epoch="4", attempt_id="3002", resume=checkpoint)
            assignment = self.bind(a)
            self.assertEqual(self.java(assignment, b"P"), b"INVALID_MESSAGE")
            self.send(p, assignment)
            steps = []
            for _ in range(25):
                frame = self.read(p)
                msg = wire004.decode(frame)
                wire004.require_report_for(msg, wire004.decode(assignment))
                self.assertEqual(self.java(frame, b"E"), frame)
                ack = self.java(frame)
                wire004.require_receipt_for(wire004.decode(ack), msg)
                self.assertEqual(self.java(ack, b"E"), ack)
                self.assertNotIn(b"artifact_ref", frame)
                if msg["type"] == "PROGRESS":
                    steps.append(msg["substep"])
                if msg["type"] in ("CHECKPOINT", "SUBMIT"):
                    ref = f"artifacts/{msg['artifactId']}.json"
                    blob = self.store.read(ref)
                    self.assertEqual(sha(blob), msg["artifactHash"])
                    payload = decode(blob)
                    for k in ("corp_code", "receipt_no", "version_id", "input_hash", "task_id",
                              "attempt_id", "lease_epoch", "input_result_id", "input_validity_version"):
                        self.assertEqual(payload[k], a[k])
                    if msg["type"] == "CHECKPOINT":
                        self.assertFalse(resumed)
                        checkpoint = dict(checkpoint_id="201", point="CP2", producer_lease_epoch="3",
                                          substep="CANDIDATES_READY", artifact_ref=ref,
                                          artifact_hash=sha(blob), format_version=payload["schema"])
                    else:
                        self.assertEqual(payload["status"], "FOUND")
                        self.assertEqual(payload["checkpoint_hash"], checkpoint["artifact_hash"])
                        self.assertTrue(payload["claims"])
                        for c in payload["claims"]:
                            self.assertEqual(c["block_id"], f"{a['receipt_no']}:{c['source']}")
                            block = blocks[c["source"]]
                            self.assertEqual(c["input_result_id"], a["input_result_id"])
                            self.assertEqual(c["quote"], block["text"])
                            self.assertEqual(c["quote_hash"], sha(c["quote"].encode()))
                            self.assertEqual(c["locator"], block["locator"])
                            loc = c["locator"]
                            fragment = self.store.read(loc["path"])[loc["start"]:loc["end"]]
                            self.assertEqual(normalized_fragment(fragment), c["quote"])
                        # Acceptance records receipt only. The next loop simulates a later
                        # independent validation rejecting the first CP3 before reallocation.
                        if resumed:
                            # Lose the final RECEIPT after processing. Reboot and acknowledge
                            # only the original submission, with no new ASSIGN or inference.
                            self.assertEqual(p.communicate(timeout=10)[0], b"")
                            p = self.worker()
                            replay = self.read(p)
                            self.assertEqual(replay, frame)
                            self.assertEqual(self.java(replay), ack)
                        self.send(p, ack)
                        break
                self.assertNotEqual(msg["type"], "ERROR")
                self.send(p, ack)
            else:
                self.fail("missing submission")
            if resumed:
                self.assertEqual(steps, ["INPUT_READY", "RESTORED"])
            else:
                self.assertIn("EXTRACT", steps)
        self.assertEqual(p.communicate(timeout=15)[0], b"")
        self.assertEqual(p.returncode, 0)


class LiveProcesses(ProcessHarness):
    def test_full_handoff_and_resume(self):
        raw, xml = (EXAMPLES/"expected.jsonl").read_bytes(), (EXAMPLES/"2026.xml").read_bytes()
        self.assertEqual(sha(raw), "4d5a1b95a8df2089e1914f793feda705bc5c7d39bd935e490da526b2cae65a42")
        self.assertEqual(sha(xml), "ce0428acef2494cb3bc1bf6cfce7ffcf8b5c9b00ce0036b201a764e94504ac03")
        ctx = dict(version=1, workerId=2, taskId=7, attemptId=8, leaseEpoch=1,
                   stage="PRIMARY", inputHash=sha(xml))
        assign = primary.encode(dict(ctx, type="ASSIGN", manifestId=uid(), messageId=uid(),
                                     acceptByUs=2051222415000000, leaseUntilUs=2051222700000000))
        self.assertEqual(self.java(assign, b"P"), assign)
        self.assertEqual(self.java(assign), b"INVALID_MESSAGE")
        file_id = uid()
        self.store.put(f"primary/{file_id}.jsonl", raw)
        for kind, extra in [("ACCEPT", {}), ("PROGRESS", dict(progressSeq=1, substep="EXPORT")),
                            ("SUBMIT", dict(artifactId=file_id, artifactHash=sha(raw)))]:
            body = primary.encode(dict(ctx, type=kind, messageId=uid(), **extra))
            report = primary.decode(body)
            primary.require_report_for(report, primary.decode(assign))
            receipt = primary.decode(self.java(body, b"P"))
            primary.require_receipt_for(receipt, report)
            self.assertEqual(receipt["decision"], "ACCEPTED")
        # Separate CP4 lookup fixture: receipt alone never establishes adoption.
        index = synthetic_index(xml)
        current = dict(stage="PRIMARY", status="DONE", is_current=True, validity="VALID",
                       corp_code="99999999", receipt_no="20260814999999", version_id="101",
                       input_result_id="501", input_validity_version="1",
                       reviewed_hash=report["artifactHash"], source_hash=sha(xml), index_hash=digest(index))
        a = project(self.store, job(), current, self.store.read(f"primary/{report['artifactId']}.jsonl"),
                    xml, index, Scripted.profile)
        _, blocks = ingest(a, self.store.read)
        self.assertEqual(list(blocks), [1, 2, 3, 6, 4])
        for b in blocks.values():
            loc = b["locator"]
            source = self.store.read(loc["path"])
            self.assertEqual(normalized_fragment(source[loc["start"]:loc["end"]]), b["text"])
        self.submit_and_resume(a, blocks)

    def test_replay_and_error(self):
        a = job()
        assignment = self.bind(a)
        p = self.worker()
        self.send(p, assignment)
        first = self.read(p)
        self.assertEqual(wire004.decode(first)["type"], "ACCEPT")
        self.send(p, self.java(first))
        error = self.read(p)
        self.assertEqual(wire004.decode(error)["errorCode"], "ARTIFACT_UNAVAILABLE")
        ack = self.java(error)
        p.communicate(timeout=10)
        again = self.worker()
        self.assertEqual(self.read(again), error)
        self.assertEqual(self.java(error), ack)
        altered = decode(error)
        altered.pop("payloadHash")
        self.assertEqual(self.java(wire004.encode(dict(altered, errorCode="INTERNAL", errorDetail="PROCESSING_FAILED"))), b"MESSAGE_CONFLICT")
        self.assertEqual(self.java(wire004.encode(dict(altered, leaseEpoch=4))), b"CONTEXT_MISMATCH")
        self.send(again, ack)
        self.assertEqual(again.communicate(timeout=10)[0], b"")


if __name__ == "__main__":
    unittest.main(verbosity=2)
