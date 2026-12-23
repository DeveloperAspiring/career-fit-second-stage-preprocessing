import tempfile
import unittest
from uuid import uuid4

from sample import job
from synthetic import fixture
from secondary.checkpoint import Store
from secondary.contracts import Fault, canonical, decode, digest, report, sha
from secondary.ingestion import PROFILE, ingest
from secondary.interop import Bridge, assign_frame, micros
from secondary.projection import project, verify_projection
from secondary.recovery import Journal
from secondary import wire004


class Interop(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(tmp.name)
        self.journal = Journal(self.store, "21")
        self.bridge = Bridge(self.store, self.journal)
        self.job, _ = fixture()
        self.mid, self.manifest = str(uuid4()), str(uuid4())
        self.store.put("bindings/"+self.manifest+".json", canonical(self.job))
        self.raw = assign_frame(self.job, self.manifest, self.mid)

    def test_context(self):
        self.assertEqual(micros("1970-01-01T00:00:01.000007Z"), 1000007)
        self.assertEqual(self.bridge.receive(self.raw), self.job)
        data = decode(self.raw)
        data.pop("payloadHash")
        for patch in (dict(resumeId=1), dict(workerId=17), dict(leaseEpoch=2), dict(taskId=2),
                      dict(attemptId=3), dict(inputHash="f"*64), dict(acceptByUs=1)):
            with self.subTest(patch=patch), self.assertRaises(Fault):
                self.bridge.receive(wire004.encode(data | patch))

    def test_error_diagnostics(self):
        assignment = self.bridge.receive(self.raw)
        for code, cat in [("BAD_CITATION","MODEL_UNAVAILABLE"), ("TOO_MANY_CLAIMS","MODEL_UNAVAILABLE"),
                          ("AMBIGUOUS_SOURCE","MODEL_UNAVAILABLE"), ("BAD_LOCATOR","INPUT_INVALID")]:
            msg = report(assignment, "ERROR", dict(code=code, substep="EXTRACT_6", last_checkpoint_id=None))
            self.journal.save(msg)
            wire = self.bridge.send(msg)
            data = decode(wire)
            self.assertEqual((data["errorCode"],data["errorDetail"],data["errorStep"]), (cat,code,"EXTRACT_6"))
            del data["payloadHash"]
            for patch in [dict(errorCode="INTERNAL"),dict(errorStep="EXTRACT_0"),
                          dict(errorDetail="EXTERNAL_DATA"),dict(errorStep="EXTRACT_5\\n")]:
                with self.assertRaises(wire004.Invalid):
                    wire004.encode(data | patch)
            del data["errorDetail"]
            with self.assertRaises(wire004.Invalid):
                wire004.encode(data)
            del data["errorStep"]
            self.assertEqual(wire004.decode(wire004.encode(data))["errorCode"], cat)

    def test_unknown_step_and_pre_upgrade_replay(self):
        a = self.bridge.receive(self.raw)
        m = report(a, "ERROR", dict(code="BAD_CITATION", substep="OTHER", last_checkpoint_id=None))
        self.journal.save(m)
        self.assertEqual(wire004.decode(self.bridge.send(m))["errorStep"], "UNKNOWN")
        old = report(a, "ERROR", dict(code="BAD_CITATION", substep="EXTRACT", last_checkpoint_id=None))
        self.journal.save(old)
        from secondary.interop import context
        before = wire004.encode(dict(context(a), type="ERROR", messageId=old["message_id"], errorCode="INPUT_INVALID"))
        self.store.put(self.journal.key(old["message_id"])+".wire", before)
        self.assertEqual(self.bridge.send(old), before)

    def test_frames(self):
        for raw in (self.raw.replace(b"SECONDARY", b"PRIMARY"), self.raw + b" "*4096,
                    self.raw.replace(b'"version":1', b'"version":1,"version":1'),
                    self.raw.replace(b'"version":1', b'"version":true'), canonical(self.job),
                    b'{"schema":"secondary-ack-v1"}'):
            with self.assertRaises(ValueError):
                self.bridge.receive(raw)

    def test_receipt_and_replay(self):
        a = self.bridge.receive(self.raw)
        msg = report(a, "ERROR", dict(code="TIMEOUT", substep="SYNTHESIZE", last_checkpoint_id=None))
        self.journal.save(msg)
        raw = self.bridge.send(msg)
        self.assertEqual(Bridge(self.store, self.journal).send(msg), raw)
        receipt = decode(raw)
        self.assertEqual(receipt.pop("errorCode"), "MODEL_UNAVAILABLE")
        self.assertEqual(receipt.pop("errorDetail"), "TIMEOUT")
        self.assertEqual(receipt.pop("errorStep"), "SYNTHESIZE")
        receipt.update(type="RECEIPT", reportHash=receipt.pop("payloadHash"), decision="ACCEPTED")
        for patch in (dict(reportHash=msg["payload_hash"]), dict(leaseEpoch=4),
                      dict(inputHash="e"*64), dict(workerId=22)):
            with self.assertRaises(ValueError):
                self.bridge.receive(wire004.encode(receipt | patch))
        ack = self.bridge.receive(wire004.encode(receipt))
        self.assertEqual(self.journal.confirm(ack), msg)
        self.assertEqual(self.journal.pending(), [])

    def test_projection(self):
        a = job()
        key = a["receipt_no"]+":6"
        row = dict(id=6, corp_code=a["corp_code"], rcept_no=a["receipt_no"], corp_name="합성",
                   period="2026", block_id=key, section="II/사업", text="연구 개발")
        source = "<P>연구 개발</P>".encode()
        raw = canonical(row)
        index = {key: dict(start=0, end=len(source), fragment_hash=sha(source),
                           text_hash=sha(row["text"].encode()))}
        snapshot = dict(stage="PRIMARY", status="DONE", validity="VALID", is_current=True,
                        reviewed_hash=sha(raw), source_hash=sha(source), index_hash=digest(index),
                        **{k:a[k] for k in ("corp_code","receipt_no","version_id",
                                           "input_result_id","input_validity_version")})
        profile = {k:digest(k) for k in PROFILE}
        result = project(self.store, a, snapshot, raw, source, index, profile)
        manifest, blocks = ingest(result, self.store.read)
        self.assertEqual(list(blocks), [6])
        verify_projection(self.store, result, manifest, blocks)
        path = self.store.path(blocks[6]["locator"]["path"])
        path.write_bytes(b"tampered")
        with self.assertRaisesRegex(Fault, "SOURCE_CHANGED"):
            verify_projection(self.store, result, manifest, blocks)
        for patch in (dict(stage="SECONDARY"), dict(is_current=False), dict(validity="BLOCKED"),
                      dict(status="RUNNING"), dict(input_result_id="502"),
                      dict(input_validity_version="2"), dict(version_id="102")):
            with self.assertRaises(Fault):
                project(self.store, a, snapshot | patch, raw, source, index, profile)
        for broken in ({}, {key: dict(index[key], end=len(source)-1)},
                       {key: dict(index[key], text_hash="f"*64)}):
            with self.assertRaises(Fault):
                project(self.store, a, dict(snapshot, index_hash=digest(broken)), raw,
                        source, broken, profile)
        with self.assertRaises(Fault):
            project(self.store, a, snapshot, raw+b" ", source, index, profile)
