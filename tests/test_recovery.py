import tempfile
import unittest
from sample import job
from secondary.recovery import Journal, failure
from secondary.contracts import Fault, report, canonical
from secondary.checkpoint import Store


class Recovery(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = Store(root.name)
        self.j = Journal(self.store, "21")
        self.msg = report(job(), "ACCEPT", {})
        self.j.save(self.msg)

    def test_restart(self):
        restored = Journal(self.store, "21")
        self.assertEqual(canonical(restored.pending()[0]), canonical(self.msg))
        ack = dict(self.msg, decision="ACCEPTED")
        for opts in (dict(worker_id="22"), dict(payload_hash="e"*64)):
            with self.assertRaises(Fault):
                restored.confirm(ack | opts)
        restored.confirm(ack)
        restored.confirm(ack)
        self.assertEqual(restored.pending(), [])
        with self.assertRaises(Fault):
            restored.confirm(ack | dict(decision="STALE"))

    def test_conflict_and_revoke(self):
        unsafe = RuntimeError("sensitive content")
        body = failure(unsafe, "READ", job())
        self.assertNotIn("sensitive", str(body))
        with self.assertRaises(Fault):
            self.j.save(report(job(), "ERROR", body, self.msg["message_id"]))
        self.j.cancel(job())
        self.assertEqual(self.j.pending(), [])
        with self.assertRaises(Fault):
            self.j.save(self.msg)
