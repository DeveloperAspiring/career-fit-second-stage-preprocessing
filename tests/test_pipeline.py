import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from synthetic import fixture
from stub_backend import Scripted
from secondary.checkpoint import Store
from secondary.contracts import canonical, decode, OWNER, Fault
from secondary.recovery import Journal
from secondary.service import Service
from secondary.worker import Worker


def ack(msg, decision="ACCEPTED"):
    return dict(schema="secondary-ack-v1", decision=decision,
                **{k: msg[k] for k in ("worker_id", "payload_hash", "message_id")})


class Integration(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.state, self.data = [Path(root.name)/name for name in ("state", "artifacts")]
        self.state.mkdir()
        self.data.mkdir()
        self.job, files = fixture()
        self.store = Store(self.data)
        for name, raw in files.items():
            self.store.put(name, raw)
        self.out = []
        self.backend = Scripted()
        self.service = Service(Worker("21"), Journal(Store(self.state), "21"),
                               self.store, self.backend, self.out.append)
        self.addCleanup(self.service.close)

    def run_job(self):
        self.service.receive(self.job)
        accepted = self.out[-1]
        self.service.receive(self.job)
        self.assertEqual(accepted, self.out[-1])
        self.service.receive(ack(accepted))
        self.service.running.result(timeout=10)

    def test_resume(self):
        self.run_job()
        self.assertEqual(self.out[-1]["message_type"], "SUBMIT", self.out[-1])
        cp = self.out[-2]["body"].copy()
        self.assertEqual(cp.pop("ordinal"), 1)
        cp.pop("input_hash")
        cp.update(checkpoint_id="201", producer_lease_epoch="3")
        self.service.receive(ack(self.out[-1], "REJECTED"))
        self.backend.calls.clear()
        self.job.update(attempt_id="3002", lease_epoch="4", resume=cp)
        self.run_job()
        self.assertEqual(self.backend.calls, ["GEMMA"])
        result = decode(self.store.read(self.out[-1]["body"]["artifact_ref"]))
        self.assertEqual(result["status"], "FOUND")
        self.assertEqual(result["checkpoint_hash"], cp["artifact_hash"])
        self.service.receive(ack(self.out[-1]))
        self.assertEqual(self.service.w.state, "IDLE")
        with self.assertRaises(Fault):
            self.service.receive(self.job)

    def test_empty(self):
        self.backend.words = "없음"
        self.run_job()
        result = decode(self.store.read(self.out[-1]["body"]["artifact_ref"]))
        self.assertEqual(result["status"], "NO_EVIDENCE")

    def test_late_ack(self):
        self.run_job()
        submission = self.out[-1]
        self.service.receive(ack(self.out[-2], "STALE"))
        self.assertIn(submission, self.service.j.pending())
        self.service.receive(ack(submission))
        self.assertEqual(self.service.j.pending(), [])

    def test_profile_change(self):
        self.backend.profile = {}
        self.run_job()
        self.assertEqual(self.out[-1]["body"]["code"], "PROFILE_MISMATCH")
        self.assertFalse(self.backend.calls)

    def test_lease_renewal(self):
        from secondary.contracts import instant
        def renew(*args):
            self.service.receive(dict(schema="secondary-renew-v1",
                                      lease_until=self.job["run_until"],
                                      **{k: self.job[k] for k in OWNER}))
            self.assertEqual(self.service.w.until, instant(self.job["run_until"]))
            raise TimeoutError("private")
        self.backend.generate = renew
        self.run_job()
        self.assertEqual(self.out[-1]["body"]["code"], "TIMEOUT")

    def test_failure(self):
        self.backend.words = ""
        self.run_job()
        self.assertEqual(self.out[-1]["body"]["code"], "EMPTY_RESPONSE")
        self.assertEqual(self.out[-1]["message_type"], "ERROR")

    def test_revoke(self):
        def revoke(*args):
            self.service.pulse()
            self.service.receive(dict(schema="secondary-revoke-v1",
                                      **{k: self.job[k] for k in OWNER}))
            return dict(answer="없음", capped=False, generated=1)
        self.backend.generate = revoke
        self.run_job()
        self.assertFalse(any(m["message_type"] in ("SUBMIT","ERROR") for m in self.out))
        self.assertEqual(self.service.j.pending(), [])
        self.assertEqual(self.service.w.state, "IDLE")

    def test_process(self):
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(
            [str(Path(__file__).parent), str(Path(__file__).parents[1]/"src")]))
        cmd = [sys.executable, "-B", "-m", "secondary", "--worker", "21",
               "--backend", "stub_backend", "--artifacts", str(self.data), "--state", str(self.state)]
        with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env) as child:
            try:
                self.assertEqual(decode(child.stdout.readline())["message_type"], "REGISTER")
                child.stdin.write(b"a"*65537+b"\n")
                child.stdin.flush()
                self.assertEqual(decode(child.stdout.readline())["message_type"], "CONTROL_REJECTED")
                child.stdin.write(canonical(self.job)+b"\n")
                child.stdin.flush()
                accepted = decode(child.stdout.readline())
                output, _ = child.communicate(canonical(ack(accepted))+b"\n", timeout=15)
            finally:
                if child.poll() is None:
                    child.kill()
        last = output.splitlines()[-1]
        self.assertEqual(decode(last)["message_type"], "SUBMIT")
        again = subprocess.run(cmd, input=b"", capture_output=True, env=env, check=True, timeout=15)
        self.assertEqual(again.stdout.splitlines()[-1], last)

    def test_bad_control(self):
        self.service.receive(self.job)
        accepted = self.out[-1]
        with self.assertRaises(Fault):
            self.service.receive(dict(ack(accepted), extra="private"))
        self.assertEqual(self.service.w.state, "ACCEPTING")
        self.assertEqual(self.service.j.pending(), [accepted])

    def test_replayed_job_after_restart(self):
        self.run_job()
        self.service.receive(ack(self.out[-1]))
        new = Service(Worker("21"), Journal(Store(self.state), "21"),
                      self.store, self.backend, self.out.append)
        self.addCleanup(new.close)
        with self.assertRaises(Fault):
            new.receive(self.job)
        self.assertEqual(new.w.state, "IDLE")
