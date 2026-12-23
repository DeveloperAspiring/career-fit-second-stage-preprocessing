import unittest
from sample import job
from secondary.contracts import Fault, instant
from secondary.worker import Worker


class WorkerTests(unittest.TestCase):
    def test_duplicate_revoke(self):
        w = Worker("21")
        a = job()
        with self.assertRaisesRegex(Fault, "NOT_OWNER"):
            w.accept(job(worker_id="22"))
        msg = w.accept(a)
        self.assertEqual(w.accept(a), msg)
        w.start(dict(msg, decision="ACCEPTED"))
        b = dict(substep="READ", processed=1, total=2)
        self.assertEqual(w.emit("PROGRESS", b)["body"]["progress_seq"], "1")
        w.control("HEARTBEAT")
        with self.assertRaisesRegex(Fault, "NO_PROGRESS"):
            w.emit("PROGRESS", b)
        with self.assertRaises(Fault):
            w.release(job(lease_epoch="2"))
        w.release(a)
        with self.assertRaises(Fault):
            w.emit("SUBMIT", {})
        with self.assertRaises(Fault):
            w.accept(a)

    def test_expiry(self):
        a = job()
        w = Worker("21", now=lambda: instant(a["accept_by"]))
        with self.assertRaisesRegex(Fault, "EXPIRED"):
            w.accept(a)
